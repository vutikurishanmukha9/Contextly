import hashlib
import json
import os
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from conftest import app, runner
from contextly.core.graph.builder import ImportGraphBuilder
from contextly.core.graph.index import ParseIndex
from contextly.core.memory.engine import MemoryEngine
from contextly.core.packer import engine as packer_module, focused
from contextly.core.packer.changes import collect_changes
from contextly.core.packer.engine import PackerEngine
from contextly.utils import io
from contextly.utils.exceptions import ContextlyError, MemoryVaultError


@pytest.fixture
def offline_packer(tmp_path, monkeypatch):
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "")
    return PackerEngine(tmp_path.resolve())


def test_focused_pack_can_read_non_code_and_reports_skipped_sources(offline_packer):
    repo = offline_packer.root_dir
    offline_packer.max_file_size = 128
    (repo / "guide.txt").write_bytes("First line\nSecond line".encode("utf-16"))
    (repo / "binary.data").write_bytes(b"\x00\x01\x02")
    (repo / "invalid.txt").write_bytes(b"\xff invalid UTF-8")
    (repo / "large.txt").write_bytes(b"x" * 129)
    (repo / "empty.txt").touch()

    pack = focused.build_focused_pack(offline_packer, [repo], "notes", raw=True, standalone=True)

    manifest = json.loads(pack.manifest.read_text(encoding="utf-8"))
    assert {item["path"]: item["decision"] for item in manifest["excerpts"]} == {
        "guide.txt": "included",
        "binary.data": "binary input",
        "invalid.txt": "unreadable source",
        "large.txt": "file exceeds configured size limit",
        "empty.txt": "empty range",
    }
    assert pack.file_count == 1 and pack.skipped_count == 4
    assert "First line\nSecond line" in pack.prompt


@pytest.mark.parametrize(("saved_budget", "full_budget", "decision"), [(100, 2000, "saved pack token budget"), (None, 100, "full prompt token budget")])
def test_focused_pack_reports_which_budget_excluded_source(offline_packer, saved_budget, full_budget, decision):
    repo = offline_packer.root_dir
    source = repo / "large.txt"
    source.write_text("Useful text " * 100, encoding="utf-8")
    pack = focused.build_focused_pack(
        offline_packer, [source], "notes", standalone=True,
        max_pack_tokens=saved_budget, max_prompt_tokens=full_budget,
    )

    manifest = json.loads(pack.manifest.read_text(encoding="utf-8"))
    assert manifest["excerpts"][0]["path"] == "large.txt"
    assert manifest["excerpts"][0]["decision"] == decision
    assert pack.file_count == 0 and pack.budget_excluded == 1
    assert manifest["prompt_tokens"] <= full_budget
    assert "Useful text" not in pack.prompt


@pytest.mark.parametrize(
    "options, message",
    [
        ({"max_prompt_tokens": 0}, "greater than zero"),
        ({"max_prompt_tokens": 1}, "too small for the focused prompt header"),
        ({"strict": True}, "locally cached cl100k_base"),
    ],
)
def test_focused_pack_does_not_publish_prompt_for_unusable_budget(offline_packer, options, message):
    repo = offline_packer.root_dir
    with pytest.raises(ContextlyError, match=message):
        focused.build_focused_pack(offline_packer, [repo], "notes", **options)

    assert not (repo / ".contextly/packs").exists()


def test_focused_pack_excludes_rule_that_exceeds_context_allowance(offline_packer):
    repo = offline_packer.root_dir
    (repo / "guide.txt").write_text("Small excerpt", encoding="utf-8")
    memory = MemoryEngine(repo)
    memory.add_rule("Docs", "Prefer concise docs", 1.0, "user-taught")
    memory.add_rule("Docs", "Expensive rule " * 200, 0.9, "user-taught")
    short, long = memory.load_memory().rules

    pack = focused.build_focused_pack(offline_packer, [repo], "docs", max_prompt_tokens=1000)
    context_layers = json.loads(pack.manifest.read_text(encoding="utf-8"))["context_layers"]

    assert {entry["id"]: entry["decision"] for entry in context_layers} == {
        short.id: "included", long.id: "context layer budget",
    }
    assert "Prefer concise docs" in pack.prompt
    assert "Expensive rule" not in pack.prompt
    assert "Small excerpt" in pack.prompt


def test_focused_pack_discards_source_changed_after_indexing(offline_packer, monkeypatch):
    repo = offline_packer.root_dir
    source = repo / "service.py"
    source.write_text("def load():\n    return 1\n", encoding="utf-8")
    plan = focused.plan_excerpts

    def plan_after_change(*args):
        candidates = plan(*args)
        source.write_text("def load():\n    return 2\n", encoding="utf-8")
        return candidates

    monkeypatch.setattr(focused, "plan_excerpts", plan_after_change)
    pack = focused.build_focused_pack(offline_packer, [repo], "load", task="load", standalone=True)

    manifest = json.loads(pack.manifest.read_text(encoding="utf-8"))
    assert any(item["decision"] == "file changed after indexing" for item in manifest["excerpts"])
    assert pack.file_count == 0
    assert "return 1" not in pack.prompt and "return 2" not in pack.prompt


def test_focused_manifest_write_failure_leaves_no_orphaned_prompt(offline_packer, monkeypatch):
    repo = offline_packer.root_dir
    (repo / "guide.txt").write_text("example", encoding="utf-8")
    original_write = focused.atomic_write

    def fail_manifest(path, *args, **kwargs):
        if path.name.endswith(".selection.json"):
            raise OSError("simulated full disk")
        return original_write(path, *args, **kwargs)

    monkeypatch.setattr(focused, "atomic_write", fail_manifest)
    with pytest.raises(OSError, match="full disk"):
        focused.build_focused_pack(offline_packer, [repo], "docs", standalone=True)

    assert list((repo / ".contextly/packs").iterdir()) == []


def test_git_comparison_reports_invalid_base(tmp_path):
    with pytest.raises(ContextlyError, match="Could not read local Git changes"):
        collect_changes(tmp_path, "nonexistent-base")


def test_corrupt_parse_cache_entry_is_rebuilt(temp_repo):
    assert runner.invoke(app, ["init", "--quick"]).exit_code == 0
    cold = ImportGraphBuilder(temp_repo, use_cache=True)
    graph = cold.build()
    assert cold.parse_count == 1 and graph.nodes
    database = temp_repo / ".contextly/parse-index.sqlite3"
    connection = sqlite3.connect(database)
    try:
        with connection:
            connection.execute("UPDATE parsed SET dto = ? WHERE path = ?", ("invalid-json", "src/index.js"))
    finally:
        connection.close()

    repaired = ImportGraphBuilder(temp_repo, use_cache=True)
    assert repaired.build().nodes == graph.nodes
    assert repaired.parse_count == 1 and repaired.cache_hits == 0
    warm = ImportGraphBuilder(temp_repo, use_cache=True)
    assert warm.build().nodes == graph.nodes
    assert warm.cache_hits == 1 and warm.parse_count == 0


def test_index_does_not_return_cached_results_for_removed_or_oversized_sources(tmp_path):
    (tmp_path / ".contextly").mkdir()
    (tmp_path / "large.py").write_bytes(b"# oversized")
    index = ParseIndex(tmp_path, ["large.py", "missing.py"], 4, no_default_excludes=False)

    try:
        assert index.read("large.py") == (None, "")
        assert index.read("missing.py") == (None, "")
    finally:
        index.close()


def test_non_database_cache_falls_back_to_live_parsing(temp_repo):
    assert runner.invoke(app, ["init", "--quick"]).exit_code == 0
    (temp_repo / ".contextly/parse-index.sqlite3").write_bytes(b"not a database")
    builder = ImportGraphBuilder(temp_repo, use_cache=True)

    assert any(node.path == "src/index.js" for node in builder.build().nodes)
    assert builder.parse_count == 1 and builder.cache_hits == 0


def test_atomic_write_preserves_existing_file_on_replace_failure(tmp_path, monkeypatch):
    target = tmp_path / "data.md"
    target.write_text("original", encoding="utf-8")

    def fail_replace(*args):
        raise PermissionError("rename denied")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(PermissionError, match="rename denied"):
        io.atomic_write(target, "replacement")

    assert target.read_text(encoding="utf-8") == "original"
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_write_fails_after_repeated_name_collisions(tmp_path, monkeypatch):
    real_open = os.open

    def collide(path, flags, *args):
        if flags & os.O_EXCL:
            raise FileExistsError(path)
        return real_open(path, flags, *args)

    monkeypatch.setattr(os, "open", collide)
    with pytest.raises(OSError, match="Could not reserve a temporary file"):
        io.atomic_write(tmp_path / "data.md", "new data")

    assert list(tmp_path.iterdir()) == []


def test_memory_lock_failure_preserves_existing_rule(tmp_path, monkeypatch):
    from portalocker.exceptions import LockException

    engine = MemoryEngine(tmp_path)
    engine.add_rule("Docs", "Existing rule", 1.0, "user-taught")
    before = engine.memory_file.read_bytes()

    def deny_lock(*args, **kwargs):
        raise LockException("busy")

    monkeypatch.setattr("portalocker.Lock", deny_lock)
    with pytest.raises(MemoryVaultError, match="Could not acquire the memory vault lock"):
        engine.clear_rules()

    assert engine.memory_file.read_bytes() == before


def test_discovery_upgrades_manual_rule_without_replacing_identifier(tmp_path):
    engine = MemoryEngine(tmp_path)
    assert engine.add_rule("Testing", "Run unit tests", 1.0, "user-taught")
    old_rule, = engine.load_memory().rules

    assert engine.add_rule("Testing", "Run unit tests", 0.8, "discovered", name="Unit tests")
    rule, = engine.load_memory().rules
    assert (rule.id, rule.name, rule.confidence) == (old_rule.id, "Unit tests", 1.0)
    assert not engine.add_rule("Testing", "Run unit tests", 0.8, "discovered", name="Unit tests")


def test_pack_publication_cleans_failed_destination(tmp_path, monkeypatch):
    completed = tmp_path / "source.part"
    completed.write_text("new pack", encoding="utf-8")
    previous = tmp_path / "notes.contextpack.md"
    previous.write_text("earlier pack", encoding="utf-8")

    def fail_replace(source, destination):
        assert source == completed and destination != previous
        raise OSError("publication denied")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(OSError, match="publication denied"):
        PackerEngine._publish_pack(completed, tmp_path, "notes")

    assert previous.read_text(encoding="utf-8") == "earlier pack"
    assert list(tmp_path.glob("*.contextpack.md")) == [previous]


def test_pack_validates_local_vocabulary_before_loading_tokenizer(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(cache))
    key = hashlib.sha1(packer_module._ENCODING_URL.encode()).hexdigest()
    vocabulary = b"mock vocabulary fixture"
    monkeypatch.setattr(packer_module, "_ENCODING_HASH", hashlib.sha256(vocabulary).hexdigest())
    requested = []
    tokenizer = SimpleNamespace(encode=lambda text, **kwargs: text.split())

    def get_encoding(name):
        requested.append(name)
        return tokenizer

    monkeypatch.setitem(sys.modules, "tiktoken", SimpleNamespace(get_encoding=get_encoding))
    (cache / key).write_bytes(b"wrong bytes")
    assert PackerEngine(tmp_path).tokenizer is None
    assert not requested

    (cache / key).write_bytes(vocabulary)
    engine = PackerEngine(tmp_path)
    source = tmp_path / "test.py"
    source.write_text("def hello():\n    return True\n", encoding="utf-8")
    tokens, method, count, output, skipped, _ = engine.pack([source], "local", max_tokens=100)

    assert requested == ["cl100k_base"]
    assert method == "Exact Tokens (cl100k_base)"
    assert count == 1 and not skipped
    assert tokens == len(output.read_text(encoding="utf-8").split())


def test_pack_omits_invalid_source_and_includes_valid_structure(offline_packer):
    repo = offline_packer.root_dir
    broken = repo / "broken.py"
    broken.write_text("def syntax_error(:", encoding="utf-8")
    (repo / "device.py").write_text(
        "class Device:\n    power: int\n\n    def level(self, unit: str) -> int:\n        return 5\n",
        encoding="utf-8",
    )

    _, _, count, output, skipped, _ = offline_packer.pack([repo], "structural")

    assert count == 1 and skipped == [broken]
    content = output.read_text(encoding="utf-8")
    assert "broken.py" not in content
    assert "**Fields**: power: int" in content
    assert "level(self: any, unit: str) -> int" in content
    assert "return 5" not in content
