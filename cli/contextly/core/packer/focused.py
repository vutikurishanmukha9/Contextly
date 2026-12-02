from dataclasses import asdict, dataclass
from functools import lru_cache
import hashlib
import json
import re
from pathlib import Path
from typing import Optional

from ...types.models import NodeType
from ...utils.exceptions import ContextlyError, ValidationError
from ...utils.io import atomic_write, sanitize_filename
from ...utils.paths import resolve_source_file, safe_resolve
from ...utils.payload import fuse_context
from ...utils.walker import RepoWalker
from ..graph.builder import ImportGraphBuilder
from ..graph.insights import summarize_imports
from ..memory.engine import MemoryEngine
from .changes import collect_changes
from .engine import PackerEngine
from .selection import Excerpt, plan_excerpts, task_terms


@dataclass
class FocusedPack:
    prompt: str
    token_count: int
    exact: bool
    file_count: int
    output: Path
    manifest: Path
    excerpt_count: int
    budget_excluded: int
    skipped_count: int


def _fence(source: str) -> str:
    longest = max((len(item) for item in re.findall(r"`+", source)), default=0)
    return "`" * max(3, longest + 1)


def _markdown_excerpt(item: Excerpt, end: int, source: str) -> str:
    path = json.dumps(item.path, ensure_ascii=True)
    symbol = f" ({item.symbol})" if item.symbol else ""
    fence = _fence(source)
    extension = re.sub(r"[^\w+-]", "", Path(item.path).suffix[1:])
    return (
        f"### Source {path} L{item.start_line}–L{end}{symbol}\n\n"
        + (f"{item.reasons[0]}\n" if item.reasons else "")
        + f"\n{fence}{extension}\n{source}\n{fence}\n\n"
    )


def build_focused_pack(
    engine: PackerEngine, targets: list[Path], pack_name: str, *, task: str = "",
    diff_base: Optional[str] = None, max_prompt_tokens: int = 16000,
    max_pack_tokens: Optional[int] = None, strict: bool = False,
    standalone: bool = False, raw: bool = False,
) -> FocusedPack:
    """Select cited source excerpts and enforce the budget on the rendered prompt."""
    root = engine.root_dir.resolve()
    if max_prompt_tokens <= 0 or (max_pack_tokens is not None and max_pack_tokens <= 0):
        raise ContextlyError("Token limits must be greater than zero.")
    exact = engine.tokenizer is not None
    if strict and not exact:
        raise ContextlyError("Strict prompt budgeting requires a locally cached cl100k_base tokenizer.")

    def count(text: str) -> int:
        if exact:
            return len(engine.tokenizer.encode(text, disallowed_special=()))
        return engine._budget_count(text)

    def eligible(path: str) -> bool:
        candidate = root / path
        return (
            candidate.is_relative_to(root)
            and any(candidate == target or candidate.is_relative_to(target) for target in targets)
            and not engine.ignorer.is_ignored(candidate)
        )

    commit, changes = collect_changes(root, diff_base) if diff_base is not None else (None, [])
    changes = [change for change in changes if eligible(change.path)]
    graph_builder = ImportGraphBuilder(
        root, max_file_size_mb=engine.config.packer.max_file_size_mb,
        no_default_excludes=engine.no_default_excludes, use_cache=True,
    )
    graph = graph_builder.build()
    candidates = [item for item in plan_excerpts(graph, changes, task) if eligible(item.path)]

    if not candidates and commit is None:
        file_paths = set()
        for target in targets:
            if target.is_file() and eligible(target.relative_to(root).as_posix()):
                file_paths.add(target)
            elif target.is_dir():
                walker = RepoWalker(target, skip_predicate=engine.ignorer.is_ignored)
                for directory, _, names in walker.walk():
                    file_paths.update(Path(directory) / name for name in names)
        ranked = engine.ranker.rank(sorted(file_paths))
        candidates = [
            Excerpt(path.relative_to(root).as_posix(), 1, 80, 1, reasons=["General repository context"])
            for path in ranked[:120]
        ]

    if raw:
        files = {}
        for item in candidates:
            if item.path not in files:
                files[item.path] = Excerpt(item.path, 1, None, item.priority, reasons=item.reasons.copy())
        candidates = list(files.values())

    indexed_hashes = {
        node.path: node.metadata.get("content_hash")
        for node in graph.nodes if node.type == NodeType.FILE
    }

    @lru_cache(maxsize=8)
    def read_lines(path: str):
        try:
            source = resolve_source_file(root / path, root)
            if engine.ignorer.is_ignored(source):
                return None, "ignored resolved source"
            with source.open("rb") as stream:
                data = stream.read(engine.max_file_size + 1)
            if len(data) > engine.max_file_size:
                return None, "file exceeds configured size limit"
            expected = indexed_hashes.get(path)
            if expected and hashlib.sha256(data).hexdigest() != expected:
                return None, "file changed after indexing"
            if data.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = data.decode("utf-16")
            else:
                if b"\x00" in data:
                    return None, "binary input"
                text = data.decode("utf-8-sig")
            return text.splitlines(), None
        except (OSError, UnicodeError, ValidationError):
            return None, "unreadable source"

    header = f"# Focused Context Pack {pack_name}\n\n"
    if task:
        header += f"## Task\n\n{task}\n\n"
    if commit:
        header += f"## Git comparison\n\nBase commit `{commit}` against the working tree.\n\n"
        if not changes:
            header += "No eligible changes in the selected scope.\n\n"
    active_files = {item.path for item in candidates}
    layers = []
    if not standalone:
        entries, hubs = summarize_imports(graph)
        overview = [
            f"- Likely entry point: {node.path}" for node in entries if node.path in active_files
        ][:4]
        overview += [
            f"- Import hub: {node.path} ({degree} importing files)"
            for node, degree in hubs if node.path in active_files
        ][:4]
        if overview:
            layers.append(("architecture", "## Repository context\n\n" + "\n".join(overview) + "\n\n"))
        terms = task_terms(task + " " + " ".join(sorted(active_files)))
        memory = MemoryEngine(root).load_memory()
        matches = [
            rule for rule in memory.rules
            if rule.source == "user-taught" or task_terms(rule.category + " " + rule.rule) & terms
        ]
        matches.sort(key=lambda rule: (-len(task_terms(rule.category + " " + rule.rule) & terms), -rule.confidence, rule.id))
        for rule in matches:
            layers.append((rule.id, f"- **{rule.category}** {rule.rule}\n"))
    layer_text = ""
    layer_status = []
    pack_text = header

    def render(pack: str, context: str) -> str:
        return pack if standalone else fuse_context(context, pack, pack_name)

    if count(render(pack_text, "")) > max_prompt_tokens or (
        max_pack_tokens is not None and count(pack_text) > max_pack_tokens
    ):
        raise ContextlyError("The token budget is too small for the focused prompt header.")

    # Reserve most of the budget for source excerpts and their provenance.
    has_rules = False
    base_tokens = count(render(pack_text, ""))
    for name, layer in layers:
        rule_heading = "\n## Applicable team conventions\n\n" if name != "architecture" and not has_rules else ""
        candidate = layer_text + rule_heading + layer
        if count(render(pack_text, candidate)) - base_tokens <= (max_prompt_tokens - base_tokens) // 4:
            layer_text = candidate
            has_rules = has_rules or name != "architecture"
            layer_status.append({"id": name, "decision": "included"})
        else:
            layer_status.append({"id": name, "decision": "context layer budget"})

    decisions = []
    included = {}
    for item in candidates:
        lines, error = read_lines(item.path)
        end = min(item.end_line or len(lines or []), len(lines or []))
        record = asdict(item)
        record["end_line"] = end if lines is not None and end >= item.start_line else item.end_line
        if error or end < item.start_line:
            record["decision"] = error or "empty range"
        elif any(start <= item.start_line and end <= stop for start, stop in included.get(item.path, ())):
            record["decision"] = "covered by an included excerpt"
        else:
            source = "\n".join(lines[item.start_line - 1:end])
            section = _markdown_excerpt(item, end, source)
            tentative_pack = pack_text + section
            if max_pack_tokens is not None and count(tentative_pack) > max_pack_tokens:
                record["decision"] = "saved pack token budget"
            elif count(render(tentative_pack, layer_text)) > max_prompt_tokens:
                record["decision"] = "full prompt token budget"
            else:
                record["decision"] = "included"
                pack_text = tentative_pack
                included.setdefault(item.path, []).append((item.start_line, end))
        decisions.append(record)

    prompt = render(pack_text, layer_text)
    token_count = count(prompt)
    report = {
        "git_base": commit,
        "changes": [asdict(change) for change in changes],
        "task": task,
        "full_prompt_budget": max_prompt_tokens,
        "saved_pack_budget": max_pack_tokens,
        "prompt_tokens": token_count,
        "token_counter": "cl100k_base" if exact else "character estimate",
        "cache": {"hits": graph_builder.cache_hits, "parsed": graph_builder.parse_count},
        "context_layers": layer_status,
        "excerpts": decisions,
    }

    packs_dir = safe_resolve(root / ".contextly" / "packs", root)
    packs_dir.mkdir(parents=True, exist_ok=True)
    import tempfile
    with tempfile.NamedTemporaryFile(dir=packs_dir, prefix=".tmp-prompt-", delete=False) as temp:
        path = Path(temp.name)
    try:
        atomic_write(path, prompt, newline="\n")
        safe_name = sanitize_filename(Path(pack_name).name) or "focused"
        output = engine._publish_pack(path, packs_dir, safe_name, suffix=".prompt.md")
        manifest = output.with_suffix(".selection.json")
        try:
            atomic_write(manifest, json.dumps(report, indent=2) + "\n")
        except BaseException:
            output.unlink(missing_ok=True)
            raise
    finally:
        path.unlink(missing_ok=True)
    budget_excluded = sum(item["decision"].endswith("token budget") for item in decisions)
    skipped_count = sum(
        item["decision"] not in {"included", "covered by an included excerpt"}
        for item in decisions
    ) - budget_excluded
    return FocusedPack(
        prompt, token_count, exact, len(included), output, manifest,
        sum(map(len, included.values())), budget_excluded, skipped_count,
    )
