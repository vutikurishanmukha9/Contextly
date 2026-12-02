import builtins
import json
from pathlib import Path

import pytest

from conftest import app, runner
from contextly.core.diagnostics import DiagnosticsContext
from contextly.core.graph.builder import ImportGraphBuilder
from contextly.core.graph.parsers.typescript import TypeScriptASTParser
from contextly.scanners.base import ScannerError
from contextly.scanners.dependencies import DependencyScanner
from contextly.types.models import RelationshipType


@pytest.mark.parametrize("manifest", ["package.json", "requirements.txt", "pyproject.toml", "Pipfile"])
@pytest.mark.parametrize("error", [PermissionError, OSError])
def test_manifest_io_failures_are_isolated_or_reported_in_strict_mode(tmp_path, monkeypatch, manifest, error):
    source = tmp_path / manifest
    source.write_text("fixture", encoding="utf-8")
    other = tmp_path / "backend/requirements.txt"
    other.parent.mkdir()
    other.write_text("flask==3.0.0\n", encoding="utf-8")
    real_open = builtins.open

    def open_manifest(path, *args, **kwargs):
        if isinstance(path, Path) and path == source:
            raise error("fixture manifest could not be read")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", open_manifest)
    scanner = DependencyScanner()
    files = [manifest, "backend/requirements.txt"]

    result = scanner.scan(tmp_path, file_paths=files)
    assert result.python == ["flask"] and not result.npm
    with pytest.raises(ScannerError, match="fixture manifest could not be read"):
        scanner.scan(tmp_path, file_paths=files, strict=True)


@pytest.mark.parametrize("manifest", ["package.json", "requirements.txt", "pyproject.toml", "Pipfile"])
def test_oversized_manifest_is_skipped_or_rejected(tmp_path, monkeypatch, manifest):
    monkeypatch.setattr("contextly.scanners.dependencies.MAX_MANIFEST_SIZE", 64)
    (tmp_path / manifest).write_text("x" * 65, encoding="utf-8")
    scanner = DependencyScanner()

    result = scanner.scan(tmp_path, file_paths=[manifest])
    assert not result.python and not result.npm
    with pytest.raises(ScannerError, match="exceeds 64 bytes"):
        scanner.scan(tmp_path, file_paths=[manifest], strict=True)


def test_requirements_stop_at_scope_boundary_and_skip_include_cycles(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (tmp_path / "foreign.txt").write_text("external-only==1\n", encoding="utf-8")
    (project / "extra.txt").write_text("-r requirements.txt\nattrs==1\n", encoding="utf-8")
    (project / "requirements.txt").write_text(
        "-r extra.txt\n-c ../foreign.txt\nFlask @ https://example.invalid/archive\n", encoding="utf-8",
    )

    result = DependencyScanner().scan(project, strict=True)

    assert result.python == ["Flask", "attrs"]


def test_typescript_import_chains_resolve_default_namespace_and_star_exports(tmp_path):
    sources = {
        "feature.ts": "export default function start() {}\nexport function check() {}\n",
        "extra.ts": "export function check() {}\n",
        "barrel.ts": 'export * from "./feature";\nexport * from "./cycle";\n',
        "cycle.ts": 'export * from "./barrel";\n',
        "ambiguous.ts": 'export * from "./feature";\nexport * from "./extra";\n',
        "consumer.ts": (
            'import start from "./feature";\nimport * as utilities from "./barrel";\n'
            'import missingDefault from "./barrel";\nimport { check as ambiguousCheck } from "./ambiguous";\n'
            'export const invoke = () => { start(); utilities.check(); missingDefault(); ambiguousCheck(); };\n'
        ),
    }
    for path, source in sources.items():
        (tmp_path / path).write_text(source, encoding="utf-8")

    graph = ImportGraphBuilder(tmp_path).build()
    nodes = {node.id: node for node in graph.nodes}
    calls = [edge for edge in graph.relationships if edge.type == RelationshipType.CALLS]
    bound = {(nodes[edge.target_id].path, nodes[edge.target_id].name) for edge in calls if edge.resolution_method == "imported_symbol"}
    unresolved = {nodes[edge.target_id].name for edge in calls if edge.resolution_method == "unresolved_import"}

    assert bound == {("feature.ts", "start"), ("feature.ts", "check")}
    assert unresolved == {"missingDefault", "ambiguousCheck"}


def test_python_dotted_import_resolves_calls_in_submodules(tmp_path):
    package = tmp_path / "services"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "auth.py").write_text("def check():\n    return True\n", encoding="utf-8")
    (tmp_path / "main.py").write_text(
        "import services.auth\n\ndef run():\n    return services.auth.check()\n", encoding="utf-8",
    )

    graph = ImportGraphBuilder(tmp_path).build()
    nodes = {node.id: node for node in graph.nodes}
    edge, = [item for item in graph.relationships if item.type == RelationshipType.CALLS]

    assert edge.resolution_method == "imported_symbol"
    assert (nodes[edge.source_id].name, nodes[edge.target_id].path, nodes[edge.target_id].name) == (
        "run", "services/auth.py", "check",
    )


def test_tsconfig_extends_fallback_and_base_url_priority(tmp_path):
    (tmp_path / "local").mkdir()
    (tmp_path / "local/helper.ts").touch()
    (tmp_path / "local/maths.ts").touch()
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared/services.ts").touch()
    (tmp_path / "tsconfig.json").write_text(json.dumps({
        "extends": ["./missing", "./base", "./tsconfig"],
        "compilerOptions": {"paths": {"@item": ["../../outside", "helper"], "@unresolved": ["missing-target"]}},
    }), encoding="utf-8")
    (tmp_path / "base.json").write_text('{"compilerOptions":{"baseUrl":"local"}}', encoding="utf-8")
    source = 'import "@item";\nimport "maths";\nimport "@unresolved";\nimport "external";'

    dto = TypeScriptASTParser().parse("entry.ts", source, str(tmp_path))

    assert not dto.error
    assert set(dto.imports) == {"local/helper", "local/maths", "local/missing-target", "external"}


def test_invalid_typescript_config_leaves_imports_available(tmp_path):
    (tmp_path / "tsconfig.json").write_text("[]", encoding="utf-8")
    diagnostics = DiagnosticsContext()
    diagnostics.clear()
    try:
        dto = TypeScriptASTParser().parse("entry.ts", 'import "external";', str(tmp_path))

        assert not dto.error and dto.imports == ["external"]
        assert any("Expected a configuration object" in item.message for item in diagnostics.get_messages())
    finally:
        diagnostics.clear()


def test_health_report_surfaces_coupling_cycles_and_unresolved_symbols(temp_python_repo):
    src = temp_python_repo / "src"
    for name, content in {
        "api/entry.py": "from src.store.helper import load\n\ndef fetch():\n    return load()\n",
        "store/helper.py": (
            "from src.api.entry import fetch\n\ndef load():\n    return fetch() or outside()\n"
            "\ndef unused():\n    return 1\n"
        ),
    }.items():
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    assert runner.invoke(app, ["init", "--quick"]).exit_code == 0

    result = runner.invoke(app, ["analyze", "--stats"])
    assert result.exit_code == 0, result.output
    for message in ["Repository Health Score", "Module Coupling", "Fat Modules", "Circular Dependencies", "Unresolved Symbols"]:
        assert message in result.output

    structured = runner.invoke(app, ["analyze", "--stats", "--format", "json"])
    assert structured.exit_code == 0, structured.output
    metrics = {metric["metric"]: metric["value"] for metric in json.loads(structured.stdout)}
    assert metrics["circular_dependencies_warning"] > 0
    assert metrics["unresolved_symbols"] > 0
    coupling = {item["module"]: (item["afferent"], item["efferent"]) for item in metrics["module_coupling"]}
    assert coupling == {"api": (1, 1), "store": (1, 1)}


def test_text_reports_bound_large_domain_lists_and_preserve_full_json(temp_python_repo):
    repo = temp_python_repo
    (repo / "src/common.py").write_text("def shared():\n    return True\n", encoding="utf-8")
    for index in range(16):
        work = repo / f"src/feature{index:02}/handler.py"
        work.parent.mkdir()
        work.write_text("from src.common import shared\n\ndef check():\n    return shared()\n", encoding="utf-8")
    (repo / "tools").mkdir()
    (repo / "tools/script.py").write_text("from src.common import shared\n", encoding="utf-8")
    assert runner.invoke(app, ["init", "--quick"]).exit_code == 0

    summary = runner.invoke(app, ["analyze", "--summary"])
    assert summary.exit_code == 0, summary.output
    assert "src/feature00" in summary.stdout and "... and 2 more" in summary.stdout

    impact = runner.invoke(app, ["impact", "src/common.py"])
    assert impact.exit_code == 0, impact.output
    assert "Files Affected:" in impact.stdout and "17" in impact.stdout
    assert impact.stdout.count("... and 7 more") == 2

    structured = runner.invoke(app, ["impact", "src/common.py", "--format", "json"])
    assert structured.exit_code == 0, structured.output
    high_risk_files = json.loads(structured.stdout)["impact"]["HIGH"]["files"]
    assert len(high_risk_files) == 17
    assert any(item["path"] == "tools/script.py" for item in high_risk_files)


def test_analyze_bounds_generated_tree_and_falls_back_for_unknown_model(temp_python_repo, monkeypatch):
    repo = temp_python_repo
    assert runner.invoke(app, ["init", "--quick"]).exit_code == 0
    config = repo / ".contextly/config.yaml"
    config.write_text("depth_limits:\n  generator_tree: 0\n  max_tree_breadth: 2\n", encoding="utf-8")
    (repo / ".contextlyignore").write_text(".contextlyignore\n", encoding="utf-8")
    (repo / "src/internal.txt").write_text("excluded detail", encoding="utf-8")
    (repo / "extra.md").write_text("outside breadth", encoding="utf-8")
    (repo / "README.md").write_bytes(b"\xff")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "0")

    result = runner.invoke(app, ["analyze", "--model", "unknown-model"])

    assert result.exit_code == 0, result.output
    context = (repo / "PROJECT_CONTEXT.md").read_text(encoding="utf-8")
    assert context.startswith("# Project Context Intelligence")
    assert "No README.md found." in context
    assert "(truncated)" in context and "(2 more items)" in context
    assert "internal.txt" not in context and "requirements.txt" not in context
    snapshot = json.loads((repo / ".contextly/analysis.json").read_text(encoding="utf-8"))
    assert snapshot["knowledge"]["generated_at"] == "1970-01-01T00:00:00+00:00"
