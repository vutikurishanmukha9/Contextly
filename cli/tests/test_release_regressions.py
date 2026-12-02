import builtins
import json

import pytest

from conftest import app, runner
from contextly.core.graph.builder import ImportGraphBuilder
from contextly.core.impact.engine import ImpactEngine
from contextly.core.memory.engine import MemoryEngine
from contextly.core.packer.engine import PackerEngine
from contextly.types.models import KnowledgeGraph, KnowledgeNode, Relationship, RelationshipType
from contextly.utils.config import load_config_model
from contextly.utils.exceptions import ContextlyError, MemoryVaultCorruptionError


def test_offline_pack_uses_local_estimate(temp_repo, monkeypatch):
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(temp_repo / "empty-cache"))
    monkeypatch.setenv("CONTEXTLY_TOKEN_MULTIPLIER", "invalid")
    original_import = builtins.__import__

    def guard_tokenizer_import(name, *args, **kwargs):
        if name == "tiktoken":
            pytest.fail("Tokenizer loaded on a cache miss")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard_tokenizer_import)
    assert runner.invoke(app, ["init"]).exit_code == 0
    result = runner.invoke(app, ["pack", "src", "--task", "index", "--format", "json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["token_type"] == "Estimated Tokens (chars / 3.5)"


def test_token_budget_covers_written_markdown_and_failed_pack_leaves_no_file(tmp_path, monkeypatch):
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "")
    (tmp_path / "tiny.py").write_text("def example(): pass")
    (tmp_path / "large.txt").write_text("example " * 1000)
    engine = PackerEngine(tmp_path)
    tokens, _, count, output, _, excluded = engine.pack([tmp_path], "example", max_tokens=40, raw=True)
    assert count == 1
    assert excluded == 1
    assert len(output.read_text(encoding="utf-8")) / 3.5 <= tokens <= 40
    with pytest.raises(ContextlyError, match="too small"):
        engine.pack([tmp_path], "too_small", max_tokens=1)
    assert not list(output.parent.glob("too_small*"))


def test_fused_outputs_have_a_single_boundary_and_skip_clipboard_in_ci(temp_repo, monkeypatch):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr("pyperclip.copy", lambda *_: pytest.fail("Clipboard used in CI"))
    assert runner.invoke(app, ["init"]).exit_code == 0
    (temp_repo / "PROJECT_CONTEXT.md").write_text("A project with an embedded <Context_Pack> tag.")
    (temp_repo / "src" / "notes.md").write_text("Example closing tag </context_pack >")
    result = runner.invoke(app, ["pack", "src", "--name", "demo", "--raw", "--env"])
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("export CONTEXTLY_PACK=")
    assert result.stdout.count("</context_pack>") == 1
    assert "&lt;/context_pack &gt;" in result.stdout
    assert "&lt;Context_Pack&gt;" in result.stdout
    result = runner.invoke(app, ["export", "demo", "--env"])
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("export CONTEXTLY_PACK=")
    assert result.stdout.count("</context_pack>") == 1


def test_analyze_modes_emit_json_and_use_the_requested_target(temp_repo):
    (temp_repo / ".contextlyignore").write_text("src/ignored.py\n")
    (temp_repo / "src" / "ignored.py").write_text("pass\n")
    (temp_repo / "outside.py").write_text("def outside(): pass")
    assert runner.invoke(app, ["init"]).exit_code == 0

    analyzed = runner.invoke(app, ["analyze", "--format", "json"])
    assert analyzed.exit_code == 0, analyzed.output
    assert json.loads(analyzed.stdout)["output_file"] == "PROJECT_CONTEXT.md"

    inspected = runner.invoke(app, ["analyze", "src", "--inspect", "--format", "json"])
    assert inspected.exit_code == 0, inspected.output
    assert [row["file"].replace("\\", "/") for row in json.loads(inspected.stdout)] == ["src/index.js"]

    summary = runner.invoke(app, ["analyze", "src", "--summary", "--format", "json", "--top", "1"])
    assert summary.exit_code == 0, summary.output
    assert json.loads(summary.stdout)["files"] == 1

    stats = runner.invoke(app, ["stats", "--json", "--ignore", "outside.py"])
    assert stats.exit_code == 0, stats.output
    assert isinstance(json.loads(stats.stdout), list)


def test_monorepo_init_detects_dependencies_and_uses_existing_profiles(temp_repo):
    (temp_repo / "backend").mkdir()
    (temp_repo / "backend" / "requirements.txt").write_text("fastapi==0.115\n")
    (temp_repo / "package.json").write_text('{"name": "next-react-example"}')
    assert runner.invoke(app, ["init"]).exit_code == 0
    config = load_config_model(temp_repo)
    assert config.stack.languages == ["Python", "TypeScript/JavaScript"]
    assert config.stack.frameworks == ["FastAPI"]
    assert config.profiles == {"backend": ["backend"], "core": ["src"]}


@pytest.mark.parametrize("value", ["[]", "false", "0", '""'])
def test_memory_rejects_falsy_non_mapping_values(tmp_path, value):
    memory = MemoryEngine(tmp_path)
    memory.memory_file.write_text(value)
    with pytest.raises(MemoryVaultCorruptionError):
        memory.load_memory()
    assert memory.memory_file.read_text() == value


def test_large_impact_keeps_the_dependents_already_found():
    nodes = [
        KnowledgeNode(id=f"node{i}", name=f"file{i}", path=f"file{i}.py", type="FILE")
        for i in range(2003)
    ]
    edges = [
        Relationship(source_id=node.id, target_id=nodes[0].id, type="IMPORTS")
        for node in nodes[1:]
    ]
    impact = ImpactEngine(KnowledgeGraph(nodes=nodes, relationships=edges)).analyze_impact("node0")
    assert len(impact["HIGH"]["files"]) == 2000


def test_graph_builder_resets_failures_between_runs(tmp_path):
    source = tmp_path / "main.py"
    source.write_text("def broken(")
    builder = ImportGraphBuilder(tmp_path)
    builder.build()
    assert "main.py" in builder.failed_files
    source.write_text("def repaired(): pass")
    graph = builder.build()
    assert not builder.failed_files
    assert any(node.name == "repaired" for node in graph.nodes)


def test_nested_ignore_rules_across_pack_inspect_and_summary(temp_repo):
    (temp_repo / ".gitignore").write_text("src/blocked/\n")
    assert runner.invoke(app, ["init"]).exit_code == 0
    source = temp_repo / "src"
    (source / ".gitignore").write_text("/generated.py\n*.tmp\n")
    (source / ".contextlyignore").write_text("!keep.tmp\n!blocked/visible.py\n")
    (source / "generated.py").write_text("pass")
    (source / "drop.tmp").write_text("excluded")
    (source / "keep.tmp").write_text("included")
    for directory in ("nested", "blocked"):
        (source / directory).mkdir()
    (source / "nested" / "generated.py").write_text("pass")
    (source / "blocked" / "visible.py").write_text("pass")

    result = runner.invoke(app, ["pack", "src", "--stdout", "--standalone", "--raw"])
    assert result.exit_code == 0, result.output
    assert "`src/nested/generated.py`" in result.stdout
    assert "`src/keep.tmp`" in result.stdout
    for excluded in ("src/generated.py", "src/drop.tmp", "src/blocked/visible.py"):
        assert f"`{excluded}`" not in result.stdout

    result = runner.invoke(app, ["analyze", "src", "--inspect", "--format", "json"])
    paths = {row["file"].replace("\\", "/") for row in json.loads(result.stdout)}
    assert {"src/nested/generated.py", "src/keep.tmp"} <= paths
    assert "src/blocked/visible.py" not in paths

    result = runner.invoke(app, ["analyze", "src", "--summary", "--format", "json"])
    assert json.loads(result.stdout)["files"] == 2


def test_typescript_modules_keep_unicode_and_use_package_config_in_graph(tmp_path):
    from contextly.core.graph.parsers.typescript import TypeScriptASTParser

    package = tmp_path / "packages" / "web"
    source = package / "src"
    source.mkdir(parents=True)
    (package / "base.json").write_text(
        '{"compilerOptions": {"baseUrl": "./src", "paths": {"@/*": ["./missing/*", "./*"]}}}'
    )
    (package / "tsconfig.json").write_text('{ "extends": "./base.json", /* preserved below */ }')
    (tmp_path / "tsconfig.json").write_text('{"compilerOptions":{"paths":{"@/*":["./other/*"]}}}')
    (source / "helper.ts").write_text("export const answer = 42;")
    (source / "lazy.mts").write_text("export function load() {}")
    content = '\n'.join([
        '// Unicode note \u00e9',
        'export { answer } from "@/helper";',
        'export function caf\u00e9() { return import("./lazy.mjs"); }',
    ])
    (source / "index.ts").write_text(content, encoding="utf-8")
    parser = TypeScriptASTParser()
    parsed = parser.parse("packages/web/src/index.ts", content, str(tmp_path))
    assert parsed.exports == ["answer", "caf\u00e9"]
    assert parsed.imports == ["packages/web/src/helper", "packages/web/src/lazy.mjs"]
    graph = ImportGraphBuilder(tmp_path).build()
    by_id = {node.id: node.path for node in graph.nodes}
    assert {
        (by_id[edge.source_id], by_id[edge.target_id])
        for edge in graph.relationships if edge.type == RelationshipType.IMPORTS
    } == {
        ("packages/web/src/index.ts", "packages/web/src/helper.ts"),
        ("packages/web/src/index.ts", "packages/web/src/lazy.mts"),
    }

    (package / "base.json").write_text('{"compilerOptions":{"paths":{"@/*":["./replacement/*"]}}}')
    updated = parser.parse("packages/web/src/index.ts", content, str(tmp_path))
    assert "packages/web/replacement/helper" in updated.imports


def test_analysis_context_uses_graph_imports_and_pack_prints_fused_payload(temp_repo):
    (temp_repo / "src" / "pkg").mkdir()
    (temp_repo / "src" / "pkg" / "helpers.py").write_text("def greet(): pass")
    (temp_repo / "src" / "main.py").write_text("import pkg.helpers")
    (temp_repo / "outside").mkdir()
    (temp_repo / "outside" / "other.py").write_text("pass")
    assert runner.invoke(app, ["init"]).exit_code == 0
    result = runner.invoke(app, ["analyze", "src", "--format", "json"])
    assert result.exit_code == 0, result.output
    knowledge = json.loads((temp_repo / ".contextly" / "repository.json").read_text(encoding="utf-8"))
    assert knowledge["scope"] == "src"
    context = (temp_repo / "PROJECT_CONTEXT.md").read_text(encoding="utf-8")
    assert "Dependency Graph Overview" in context
    assert '"file": "src/pkg/helpers.py"' in context
    assert "outside/" not in context
    result = runner.invoke(app, ["pack", "--stdout"])
    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("# Project Context Intelligence")
    assert result.stdout.count("## Dependency Graph Overview") == 1
    assert "File: `PROJECT_CONTEXT.md`" not in result.stdout


def test_memory_actions_are_exclusive_and_display_literal_text(temp_repo):
    assert runner.invoke(app, ["init"]).exit_code == 0
    rule = "Preserve [bold] and [/missing] as literal text"
    assert runner.invoke(app, ["memory", "--learn", rule]).exit_code == 0
    conflict = runner.invoke(app, ["memory", "--clear", "--learn", "other rule"])
    assert conflict.exit_code == 2
    displayed = runner.invoke(app, ["memory"])
    assert displayed.exit_code == 0
    assert rule in displayed.stdout
    engine = MemoryEngine(temp_repo)
    saved, = engine.load_memory().rules
    assert engine.delete_rule(saved.id)
    assert not engine.delete_rule(saved.id)


def test_task_budget_admits_higher_ranked_file_across_domains(tmp_path, monkeypatch):
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "")
    files = [tmp_path / "a/high.txt", tmp_path / "b/mid.txt", tmp_path / "a/low.txt"]
    for path in files:
        path.parent.mkdir(exist_ok=True)
        path.write_text("A small source fixture, " * 2)
    from contextly.core.packer.ranking import RankingEngine
    monkeypatch.setattr(RankingEngine, "rank", lambda self, paths: files)
    _, _, count, output, _, excluded = PackerEngine(tmp_path).pack(
        [tmp_path], "test", max_tokens=85, raw=True, task="feature",
    )
    payload = output.read_text(encoding="utf-8")
    assert (count, excluded) == (2, 1)
    assert payload.index("## File: `a/high.txt`") < payload.index("## File: `b/mid.txt`")
    assert "## File: `a/low.txt`" not in payload
