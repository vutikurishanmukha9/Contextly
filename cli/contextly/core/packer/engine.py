import collections
import hashlib
import math
import os
import codecs
import tempfile
import time
import uuid
from itertools import groupby
from pathlib import Path
from typing import Tuple, List, Optional

from ...utils.ignore import IgnoreEngine
from ...utils.exceptions import ContextlyError, ValidationError
from ...utils.paths import resolve_source_file, safe_resolve
from .ranking import RankingEngine
from ..graph.parsers.registry import ParserRegistry
from .formatter import KnowledgeFormatter
from ..diagnostics import DiagnosticsContext
from ..graph.builder import ImportGraphBuilder
from ..graph.validator import GraphValidator

_ENCODING_URL = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
_ENCODING_HASH = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"


def _cleanup_stale_temp_files(packs_dir: Path) -> None:
    """Remove abandoned Contextly temporary files without touching current writes."""
    cutoff = time.time() - 24 * 60 * 60
    for pattern in (".tmp-pack-*.part", "*.contextpack.md.part"):
        for path in packs_dir.glob(pattern):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                pass


def _load_cached_tokenizer():
    """Use the local tiktoken vocabulary when present and verified."""
    cache_dir = os.environ.get(
        "TIKTOKEN_CACHE_DIR",
        os.environ.get("DATA_GYM_CACHE_DIR", str(Path(tempfile.gettempdir()) / "data-gym-cache")),
    )
    if not cache_dir:
        return None
    cache_key = hashlib.sha1(_ENCODING_URL.encode()).hexdigest()
    try:
        with (Path(cache_dir) / cache_key).open("rb") as cache_file:
            data = cache_file.read(2 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() == _ENCODING_HASH:
            import tiktoken
            return tiktoken.get_encoding("cl100k_base")
    except (ImportError, OSError, ValueError):
        pass
    return None


class PackerEngine:
    def __init__(self, root_dir: Path, no_default_excludes: bool = False):
        self.root_dir = root_dir
        self.no_default_excludes = no_default_excludes
        self.ignorer = IgnoreEngine(root_dir, no_default_excludes=no_default_excludes)
        self.ranker = RankingEngine(root_dir)
        self.tokenizer = _load_cached_tokenizer()
        self.token_multiplier = 3.5
        if self.tokenizer is None:
            try:
                multiplier = float(os.environ.get("CONTEXTLY_TOKEN_MULTIPLIER", "3.5"))
                if math.isfinite(multiplier) and multiplier > 0:
                    self.token_multiplier = multiplier
            except ValueError:
                pass

        from ...utils.config import load_config_model
        self.config = load_config_model(root_dir)
        self.max_file_size = int(self.config.packer.max_file_size_mb * 1024 * 1024)

    def _estimate_tokens(self, text: str) -> float:
        """Fast character-count heuristic for in-loop token budget enforcement."""
        return len(text) / self.token_multiplier

    def _exact_token_count(self, text: str) -> int:
        """Exact token count using tiktoken. Falls back to heuristic if unavailable."""
        if self.tokenizer:
            try:
                return len(self.tokenizer.encode(text, disallowed_special=()))
            except ValueError:
                return int(len(text) / self.token_multiplier)
        return int(len(text) / self.token_multiplier)

    def _is_binary_file(self, first_kb: bytes) -> bool:
        """
        Detects binary files by checking for null bytes, with an exemption
        for UTF-16 encoded text files which legitimately contain null bytes.
        """
        if b'\x00' not in first_kb:
            return False

        # Check if this might be UTF-16 before classifying as binary
        import codecs
        has_bom = first_kb.startswith(codecs.BOM_UTF16_LE) or first_kb.startswith(codecs.BOM_UTF16_BE)
        even_kb = first_kb if len(first_kb) % 2 == 0 else first_kb[:-1]
        for encoding in ('utf-16', 'utf-16-le', 'utf-16-be'):
            try:
                text = even_kb.decode(encoding, errors='strict')
                if text:
                    if has_bom:
                        return False
                    ascii_chars = sum(1 for c in text if ord(c) < 128 and (c.isprintable() or c.isspace()))
                    if (ascii_chars / len(text)) > 0.3:
                        return False  # Valid UTF-16 text, not binary
            except Exception:
                continue

        return True  # Contains null bytes and is not valid UTF-16

    def pack(self, target_paths: List[Path], pack_name: str, max_tokens: Optional[int] = None, raw: bool = False, task: Optional[str] = None, force: bool = False) -> Tuple[int, str, int, Path, List[Path], int]:
        """
        Creates a context pack for the target directories.
        Returns:
            tuple: (token_estimate, token_type, file_count, output_file, skipped_files, excluded_count)
        """
        if max_tokens is not None and max_tokens <= 0:
            raise ContextlyError("The token limit must be greater than zero.")

        for target_path in target_paths:
            try:
                if target_path.is_dir():
                    next(target_path.iterdir(), None)
            except (PermissionError, OSError) as e:
                raise ContextlyError(f"Cannot access target directory {target_path}: {e}")

        # Phase 1: Collect all files
        all_files_set = set()
        skipped_files = []
        for target_path in target_paths:
            try:
                try:
                    target_path = safe_resolve(target_path, self.root_dir)
                except ValidationError:
                    DiagnosticsContext().add_warning("PackerEngine", f"Path traversal attempt blocked: {target_path}")
                    continue

                if target_path.is_file():
                    if not self.ignorer.is_ignored(target_path):
                        all_files_set.add(target_path)
                    continue
                    
                for root, dirs, files in os.walk(target_path):
                    root_path = Path(root)
                    try:
                        root_path = safe_resolve(root_path, self.root_dir)
                    except ValidationError:
                        DiagnosticsContext().add_warning("PackerEngine", f"Path traversal attempt blocked: {root_path}")
                        dirs[:] = []
                        continue
                    
                    # Prune ignored directories in-place to avoid deep traversal
                    dirs[:] = [d for d in dirs if not self.ignorer.is_ignored(root_path / d)]
                    
                    for f in files:
                        file_path = root_path / f
                        if not self.ignorer.is_ignored(file_path):
                            all_files_set.add(file_path)
            except (PermissionError, OSError):
                pass
                
        # Phase 2: Rank files
        all_files = []
        total_size = 0
        for path in all_files_set:
            try:
                resolved = resolve_source_file(path, self.root_dir)
                if self.ignorer.is_ignored(resolved):
                    continue
                size = resolved.stat().st_size
            except (ValidationError, OSError):
                skipped_files.append(path)
                continue
            if size > self.max_file_size:
                skipped_files.append(path)
                continue
            total_size += size
            all_files.append(path)

        if not force and max_tokens is None:
            estimated_tokens = int(total_size / self.token_multiplier)
            if estimated_tokens > 100000:
                raise ContextlyError(
                    f"Estimated context size (~{estimated_tokens:,} tokens) is very large and may "
                    "exceed LLM context windows.\nUse --force to generate anyway, or use --max-tokens "
                    "to limit the size."
                )

        ranker = self.ranker
        if task:
            builder = ImportGraphBuilder(
                self.root_dir, no_default_excludes=self.no_default_excludes, use_cache=True,
            )
            graph = GraphValidator().validate(builder.build())
            ranker = RankingEngine(self.root_dir, task=task, graph=graph)
        ranked_files = ranker.rank(all_files)

        header_text = f"# Context Pack: {pack_name}\n\n"
        if task:
            header_text += (
                f"## Navigation Guidance\n\nTask: {task}\n\n"
                "Files are ordered by relevance.\n\n"
            )

        def domain_for(path: Path) -> str:
            parts = path.relative_to(self.root_dir).parts
            if len(parts) < 2:
                return "root"
            if parts[0] in {"src", "app", "lib", "cli", "frontend", "backend"}:
                return "/".join(parts[:2]) if len(parts) > 2 else "root"
            return parts[0]

        if task or max_tokens is not None:
            # Consume the budget in rank order across domains.
            domain_sections = groupby(ranked_files, key=domain_for)
        else:
            domain_groups = collections.defaultdict(list)
            for path in ranked_files:
                domain_groups[domain_for(path)].append(path)
            domain_sections = domain_groups.items()

        packs_dir = safe_resolve(self.root_dir / ".contextly" / "packs", self.root_dir)
        packs_dir.mkdir(parents=True, exist_ok=True)
        _cleanup_stale_temp_files(packs_dir)

        selected_files = []
        excluded_files = []
        fd, temp_path_str = tempfile.mkstemp(dir=packs_dir, prefix=".tmp-pack-", suffix=".part")
        temp_path = Path(temp_path_str)
        try:
            try:
                stream = os.fdopen(fd, "w+b")
            except BaseException:
                os.close(fd)
                raise

            with stream:
                header = header_text.encode("utf-8")
                if max_tokens is not None and self._budget_count(header_text) > max_tokens:
                    # Task guidance is optional. Keep the pack header if it fits.
                    header_text = f"# Context Pack: {pack_name}\n\n"
                    header = header_text.encode("utf-8")
                    if self._budget_count(header_text) > max_tokens:
                        raise ContextlyError("The token limit is too small for the pack header.")
                stream.write(header)
                used_tokens = self._budget_count(header_text)
                character_count = len(header_text)

                for domain, paths in domain_sections:
                    domain_header = f"## Domain: `{domain}`\n\n"
                    domain_pending = True
                    for path in paths:
                        # Reads are bounded independently from the token budget. Treat input
                        # failures as skipped files and let output I/O failures abort the pack.
                        try:
                            resolved = resolve_source_file(path, self.root_dir)
                            with open(resolved, "rb") as input_file:
                                data = input_file.read(self.max_file_size + 1)
                            if len(data) > self.max_file_size or self._is_binary_file(data[:1024]):
                                skipped_files.append(path)
                                continue
                            section = self._format_section(path, data, raw)
                        except Exception as error:
                            skipped_files.append(path)
                            DiagnosticsContext().add_warning(
                                "PackerEngine", f"Failed to pack {path.name}: {error}"
                            )
                            continue

                        if domain_pending:
                            section = domain_header + section
                        if max_tokens is not None:
                            section_tokens = self._budget_count(section)
                            if used_tokens + section_tokens > max_tokens:
                                excluded_files.append(path)
                                continue
                            used_tokens += section_tokens

                        start = stream.tell()
                        stream.write(section.encode("utf-8"))
                        selected_files.append((path, start, character_count))
                        character_count += len(section)
                        domain_pending = False

                # Tokenization can cross section boundaries. Check the actual document
                # before publishing it, and drop tail sections if it exceeds the cap.
                token_estimate = self._stream_token_count(stream, character_count)
                while max_tokens is not None and token_estimate > max_tokens:
                    path, offset, character_count = selected_files.pop()
                    excluded_files.append(path)
                    stream.truncate(offset)
                    token_estimate = self._stream_token_count(stream, character_count)

                if excluded_files:
                    footer = (
                        "## Excluded Files (Token Limit)\n"
                        f"The following {len(excluded_files)} files were excluded to fit within "
                        f"the {max_tokens} token limit:\n"
                        + "".join(
                            f"- `{path.relative_to(self.root_dir).as_posix()}`\n"
                            for path in excluded_files
                        )
                    )
                    stream.seek(0, os.SEEK_END)
                    offset = stream.tell()
                    stream.write(footer.encode("utf-8"))
                    count_with_footer = self._stream_token_count(stream, character_count + len(footer))
                    if count_with_footer > max_tokens:
                        stream.truncate(offset)
                    else:
                        token_estimate = count_with_footer

            output_file = self._publish_pack(temp_path, packs_dir, Path(pack_name).name)
        finally:
            temp_path.unlink(missing_ok=True)

        token_type = (
            "Exact Tokens (cl100k_base)" if self.tokenizer is not None
            else f"Estimated Tokens (chars / {self.token_multiplier})"
        )
        return token_estimate, token_type, len(selected_files), output_file, skipped_files, len(excluded_files)

    def _budget_count(self, text: str) -> int:
        if self.tokenizer is not None:
            return self._exact_token_count(text)
        return math.ceil(self._estimate_tokens(text))

    def _stream_token_count(self, stream, character_count: int) -> int:
        if self.tokenizer is None:
            return math.ceil(character_count / self.token_multiplier)
        stream.seek(0)
        return self._budget_count(stream.read().decode("utf-8"))

    def _format_section(self, path: Path, data: bytes, raw: bool) -> str:
        relative_path = path.relative_to(self.root_dir).as_posix()
        extension = path.suffix.lstrip(".")
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            encoding = "utf-16"
        else:
            encoding = "utf-8-sig"
        content = data.decode(encoding, errors="replace" if raw else "strict")

        if raw:
            return f"## File: `{relative_path}`\n```{extension}\n{content}\n```\n\n"

        parser = ParserRegistry.get_parser(extension)
        if parser is None:
            metadata = KnowledgeFormatter.format_metadata_fallback(str(path), content)
            return f"### File: `{relative_path}`\n{metadata}\n\n"

        parsed = parser.parse(str(path), content, str(self.root_dir))
        if parsed.error:
            raise ContextlyError(parsed.error)
        knowledge = KnowledgeFormatter.format_file_knowledge(parsed)
        return f"### File: `{relative_path}`\n```{extension}\n{knowledge}\n```\n\n"

    @staticmethod
    def _publish_pack(temp_path: Path, packs_dir: Path, name: str, *, suffix: str = ".contextpack.md") -> Path:
        output = packs_dir / f"{name}{suffix}"
        for _ in range(10):
            try:
                fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
            except FileExistsError:
                output = packs_dir / f"{name}_{uuid.uuid4().hex[:8]}{suffix}"
            else:
                try:
                    os.replace(temp_path, output)
                except BaseException:
                    output.unlink(missing_ok=True)
                    raise
                return output
        raise ContextlyError(f"Could not reserve an output file for context pack {name}.")
