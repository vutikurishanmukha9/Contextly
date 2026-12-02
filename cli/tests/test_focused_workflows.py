import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from conftest import app, runner, stream_runner
from contextly.core.analyzer.snapshot import AnalysisSnapshot
from contextly.core.explainer.engine import ExplainerEngine
from contextly.core.graph.builder import ImportGraphBuilder
from contextly.core.packer.changes import collect_changes
from contextly.types.models import RelationshipType


def git(root, *args):
    if not shutil.which("git"):
        pytest.skip("Git is needed for change-aware packing")
    result = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def commit_all(root):
    git(root, "add", "--", ".")
    git(root, "-c", "user.name=Contextly Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "fixture")
    return git(root, "rev-parse", "HEAD")


def write(root, path, source):
    destination = root / path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(source, encoding="utf-8")
    return destination


@pytest.fixture
def tracked_repo(temp_repo):
    git(temp_repo, "init", "-q")
    assert runner.invoke(app, ["init"]).exit_code == 0
    write(temp_repo, ".gitignore", ".contextly/\nPROJECT_CONTEXT.md\n")
    return temp_repo


def test_import_bindings_and_impact_chains(tracked_repo):
    root = tracked_repo
    write(root, "src/primary.py", "def check():\n    return 'primary'\n")
    write(root, "src/unrelated.py", "def check():\n    return 'unrelated'\n")
    write(root, "src/api.py", "from primary import check as validate\n\ndef run():\n    return validate()\n"
          "\ndef shadow(validate):\n    return validate()\n")
    write(root, "src/ts/impl.ts", "export function check() { return 1; }\n")
    write(root, "src/ts/index.ts", 'export { check as validate } from "./impl.js";\n')
    write(root, "src/ts/consumer.ts", 'import { validate as runCheck } from "./index";\n'
          "export const run = () => runCheck();\n")

    graph = ImportGraphBuilder(root).build()
    lookup = {node.id: node for node in graph.nodes}
    calls = [edge for edge in graph.relationships if edge.type == RelationshipType.CALLS]
    bound = {
        (lookup[edge.source_id].path, lookup[edge.target_id].path, edge.location.start_line)
        for edge in calls if edge.resolution_method == "imported_symbol"
    }
    assert bound == {("src/api.py", "src/primary.py", 4), ("src/ts/consumer.ts", "src/ts/impl.ts", 2)}
    assert any(edge.resolution_method == "unresolved_shadowed" and edge.confidence == 0 for edge in calls)

    result = runner.invoke(app, ["impact", "src/primary.py::check", "--format", "json"])
    assert result.exit_code == 0, result.output
    findings = json.loads(result.stdout)["impact"]["HIGH"]["entities"]
    assert [item["name"] for item in findings] == ["run"]
    assert findings[0]["chain"][0]["location"] == {"path": "src/api.py", "start_line": 4, "end_line": 4}


def test_diff_tracks_staged_unstaged_untracked_and_removals(tracked_repo):
    root = tracked_repo
    change = write(root, "src/a file.py", "return_value = 0\n")
    remove = write(root, "src/removed.py", "old = 1\n")
    rename = write(root, "src/before.py", "same = True\n")
    base = commit_all(root)
    change.write_text("return_value = 1\n")
    git(root, "add", "--", "src/a file.py")
    change.write_text("return_value = 2\n")
    write(root, "src/untracked.py", "fresh = 1\n")
    remove.unlink()
    rename.rename(root / "src/after.py")
    git(root, "add", "-A")
    write(root, "src/worktree_only.py", "fresh = 2\n")
    revision, changes = collect_changes(root, base)
    assert revision == base
    observed = {item.path: item for item in changes}
    assert observed["src/a file.py"].ranges == [(1, 1)]
    assert observed["src/after.py"].previous_path == "src/before.py"
    assert observed["src/removed.py"].status == "D"
    assert observed["src/worktree_only.py"].status == "A"


def test_exact_full_prompt_budget_and_manifest(tracked_repo, monkeypatch):
    root = tracked_repo
    original = write(root, "src/payments.py", "def charge():\n    return 'old'\n")
    write(root, "src/caller.py", "from payments import charge\n\ndef dispatch():\n    return charge()\n")
    write(root, "tests/test_payments.py", "from payments import charge\n\ndef test_charge():\n    assert charge()\n")
    base = commit_all(root)
    original.write_text("def charge():\n    return 'new'\n")
    assert runner.invoke(app, ["memory", "--learn", "Keep payment routines deterministic"]).exit_code == 0

    class FixtureTokenizer:
        def encode(self, text, **kwargs):
            return range(len(text))

    monkeypatch.setattr("contextly.core.packer.engine._load_cached_tokenizer", FixtureTokenizer)
    args = ["pack", "--diff-base", base, "--task", "payment", "--max-prompt-tokens", "1800", "--strict-prompt-budget"]
    result = runner.invoke(app, args + ["--format", "json"])
    assert result.exit_code == 0, result.output
    metadata = json.loads(result.stdout)
    payload = (root / metadata["output_location"]).read_text(encoding="utf-8")
    manifest = json.loads((root / metadata["selection_manifest"]).read_text(encoding="utf-8"))
    assert len(payload) == metadata["prompt_tokens"] == manifest["prompt_tokens"] <= 1800
    assert metadata["exact_prompt_tokens"]
    assert "Keep payment routines deterministic" in payload
    assert "return 'new'" in payload and "return charge()" in payload and "assert charge()" in payload
    included = {(item["path"], item["start_line"]) for item in manifest["excerpts"] if item["decision"] == "included"}
    assert ("src/payments.py", 1) in included
    assert any(path == "tests/test_payments.py" for path, _ in included)
    stdout = runner.invoke(app, args + ["--stdout"])
    assert stdout.exit_code == 0, stdout.output
    assert stdout.stdout == payload


def test_strict_budget_requires_tokenizer(tracked_repo, monkeypatch):
    monkeypatch.setattr("contextly.core.packer.engine._load_cached_tokenizer", lambda: None)
    result = stream_runner.invoke(app, ["pack", "--strict-prompt-budget", "--stdout"])
    assert result.exit_code == 1
    assert not result.stdout
    assert "locally cached" in result.stderr


def test_incremental_index_checks_content_and_typescript_config(tracked_repo):
    root = tracked_repo
    source = write(root, "src/util.py", "def first(): pass\n")
    config = write(root, "tsconfig.json", '{"compilerOptions":{"paths":{"@/*":["./a/*"]}}}')
    write(root, "src/use.ts", 'import { fn } from "@/fn"; export const use = () => fn();')
    write(root, "a/fn.ts", "export function fn() {}")
    write(root, "b/fn.ts", "export function fn() {}")
    builder = ImportGraphBuilder(root, use_cache=True)
    builder.build()
    assert builder.parse_count >= 4 and builder.cache_hits == 0
    other_limit = ImportGraphBuilder(root, max_file_size_mb=5, use_cache=True)
    other_limit.build()
    assert other_limit.parse_count == 0 and other_limit.cache_hits >= 4
    builder.build()
    assert builder.parse_count == 0 and builder.cache_hits >= 4

    before = source.stat()
    source.write_text("def other(): pass\n")
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    graph = builder.build()
    assert builder.parse_count == 1
    assert any(node.name == "other" for node in graph.nodes)
    config.write_text('{"compilerOptions":{"paths":{"@/*":["./b/*"]}}}')
    graph = builder.build()
    assert builder.parse_count > 1 and builder.cache_hits == 1
    files = {node.id: node.path for node in graph.nodes}
    assert any(edge.type == RelationshipType.IMPORTS and files[edge.target_id] == "b/fn.ts" for edge in graph.relationships)


def test_analysis_keeps_previous_published_snapshot_on_write_error(tracked_repo, monkeypatch):
    root = tracked_repo
    (root / "src/a").mkdir()
    write(root, "src/a/main.py", "def previous(): pass")
    assert runner.invoke(app, ["analyze"]).exit_code == 0
    analysis = root / ".contextly" / "analysis.json"
    before = analysis.read_bytes()
    snapshot = AnalysisSnapshot.model_validate_json(before)
    assert snapshot.context == (root / "PROJECT_CONTEXT.md").read_text(encoding="utf-8")

    write(root, "src/a/main.py", "def replacement(): pass")
    from contextly.utils import io
    original_write = io.atomic_write

    def reject_generation(path, content, **kwargs):
        if Path(path) == analysis:
            raise OSError("simulated failure")
        original_write(path, content, **kwargs)

    monkeypatch.setattr(io, "atomic_write", reject_generation)
    assert runner.invoke(app, ["analyze"]).exit_code == 1
    assert analysis.read_bytes() == before
    knowledge = ExplainerEngine(root)._load_knowledge()
    assert any(node.name == "previous" for node in knowledge.graph.nodes)
