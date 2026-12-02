import json
from types import SimpleNamespace

import pytest

from conftest import app, runner, stream_runner
from contextly.scanners.base import ScannerError
from contextly.utils.exceptions import ContextlyError


@pytest.fixture
def initialized_repo(temp_repo):
    result = runner.invoke(app, ["init", "--quick"])
    assert result.exit_code == 0, result.output
    return temp_repo


@pytest.mark.parametrize(
    "arguments, message",
    [
        (["analyze", "--format", "yaml"], "Use text or json"),
        (["analyze", "--summary", "--stats"], "Choose one"),
        (["impact", "auth", "--format", "yaml"], "Use text or json"),
        (["impact", "auth", "--explain", "--format", "json"], "available for dependency impact"),
        (["memory", "--learn", "  "], "non-whitespace"),
        (["pack", "--format", "yaml"], "Use text or json"),
        (["pack", "--stdout", "--env"], "Choose one"),
    ],
)
def test_cli_rejects_unsupported_options_without_mutating_repository(temp_repo, arguments, message):
    result = runner.invoke(app, arguments)

    assert result.exit_code == 2
    assert message in " ".join(result.output.split())
    assert not (temp_repo / ".contextly").exists()


@pytest.mark.parametrize("target, message", [("..", "inside"), ("missing", "not a valid directory")])
def test_analyze_reports_invalid_scope_as_json(initialized_repo, target, message):
    result = runner.invoke(app, ["analyze", target, "--format", "json"])

    assert result.exit_code == 1
    assert message in json.loads(result.stdout)["error"]
    assert not (initialized_repo / "PROJECT_CONTEXT.md").exists()


@pytest.mark.parametrize(
    "error, label",
    [
        (ScannerError, "Scanner Error"),
        (ContextlyError, "Context-Ly Error"),
        (RuntimeError, "Unexpected Error"),
    ],
)
def test_analyze_serializes_scanner_and_engine_failures(initialized_repo, monkeypatch, error, label):
    def unavailable(*args):
        raise error("fixture failure")

    monkeypatch.setattr("contextly.commands.analyze.AnalyzerEngine.analyze", unavailable)
    result = runner.invoke(app, ["analyze", "--format", "json"])

    assert result.exit_code == 1
    assert json.loads(result.stdout) == {"error": f"{label}: fixture failure"}
    assert not (initialized_repo / "PROJECT_CONTEXT.md").exists()


@pytest.mark.parametrize("mode", ["--stdout", "--env"])
def test_pack_missing_target_keeps_payload_stream_empty(initialized_repo, mode):
    result = stream_runner.invoke(app, ["pack", "missing", mode])

    assert result.exit_code == 1
    assert not result.stdout
    assert "Target directory does not exist" in result.stderr


def test_pack_dot_name_uses_repository_name(initialized_repo):
    result = runner.invoke(app, ["pack", "src", "--name", ".", "--format", "json"])

    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["pack_name"] == initialized_repo.name
    assert (initialized_repo / report["output_location"]).is_file()


@pytest.mark.parametrize("scripted", [False, True])
def test_unreadable_architecture_preserves_pack_without_emitting_partial_prompt(initialized_repo, monkeypatch, scripted):
    architecture = initialized_repo / "PROJECT_CONTEXT.md"
    architecture.write_bytes(b"\xff")
    monkeypatch.delenv("CI", raising=False)

    def reject_clipboard(*args):
        pytest.fail("Unreadable architecture must not be copied")

    monkeypatch.setattr("pyperclip.copy", reject_clipboard)
    result = stream_runner.invoke(app, ["pack", "src", "--name", "safe-pack", *(["--stdout"] if scripted else [])])

    assert (initialized_repo / ".contextly/packs/safe-pack.contextpack.md").is_file()
    if scripted:
        assert result.exit_code == 1
        assert not result.stdout
        assert "Error:" in result.stderr
    else:
        assert result.exit_code == 0, result.output
        assert "Could not prepare clipboard payload" in result.stdout


def test_pack_rejects_nul_when_exporting_shell_assignment(initialized_repo):
    (initialized_repo / "PROJECT_CONTEXT.md").write_text("Context\0here", encoding="utf-8")
    result = stream_runner.invoke(app, ["pack", "src", "--env"])

    assert result.exit_code == 1
    assert not result.stdout
    assert "contains a NUL character" in result.stderr


def test_clipboard_failure_preserves_fused_pack_file(initialized_repo, monkeypatch):
    import pyperclip

    monkeypatch.delenv("CI", raising=False)
    (initialized_repo / "PROJECT_CONTEXT.md").write_text("Architecture for this fixture", encoding="utf-8")

    def unavailable(prompt):
        assert "Architecture for this fixture" in prompt
        assert "<context_pack" in prompt
        raise pyperclip.PyperclipException("No clipboard")

    monkeypatch.setattr(pyperclip, "copy", unavailable)
    result = runner.invoke(app, ["pack", "src"])

    assert result.exit_code == 0, result.output
    assert "Clipboard unavailable" in result.stdout
    assert (initialized_repo / ".contextly/packs/src.contextpack.md").is_file()


@pytest.mark.parametrize("arguments", [[], ["--learn", "Keep tests"], ["--delete", "old"], ["--clear"]])
def test_memory_cannot_read_or_overwrite_invalid_vault(initialized_repo, arguments):
    vault = initialized_repo / ".contextly/memory/rules.yaml"
    invalid_yaml = b"rules: [unfinished"
    vault.parent.mkdir(parents=True, exist_ok=True)
    vault.write_bytes(invalid_yaml)

    result = runner.invoke(app, ["memory", *arguments])

    assert result.exit_code == 1
    assert "Memory Error" in result.output
    assert vault.read_bytes() == invalid_yaml


def test_memory_reports_vault_initialization_error(initialized_repo, monkeypatch):
    def unavailable(*args):
        raise PermissionError("cannot make vault directory")

    monkeypatch.setattr("contextly.commands.memory.MemoryEngine", unavailable)
    result = runner.invoke(app, ["memory"])

    assert result.exit_code == 1
    assert "cannot make vault directory" in result.output


def test_impact_serializes_failure_to_stderr_without_writing_a_payload(temp_repo):
    result = stream_runner.invoke(app, ["impact", "src/index.js", "--format", "json"])

    assert result.exit_code == 1
    assert not result.stdout
    assert "init" in json.loads(result.stderr)["error"]


def test_legacy_explain_prints_generated_payload_if_export_fails(initialized_repo, monkeypatch):
    monkeypatch.setattr("contextly.commands.explain.ExplainerEngine.explain", lambda *args: "Generated auth context")

    def unavailable(*args):
        raise PermissionError("output denied")

    monkeypatch.setattr("contextly.commands.explain.save_command_result", unavailable)
    result = runner.invoke(app, ["explain", "auth", "--no-clipboard"])

    assert result.exit_code == 0, result.output
    assert "output denied" in result.stdout
    assert "Generated auth context" in result.stdout


@pytest.mark.parametrize("as_json", [False, True])
def test_legacy_stats_reports_missing_directory_without_creating_it(temp_repo, as_json):
    result = runner.invoke(app, ["stats", "--path", "absent", *(["--json"] if as_json else [])])

    assert result.exit_code == 1
    assert not (temp_repo / "absent").exists()
    if as_json:
        error, = json.loads(result.stdout)
        assert error["metric"] == "error" and "absent" in error["value"]
    else:
        assert "absent" in result.stdout


@pytest.mark.parametrize("as_json", [False, True])
def test_summary_reports_unavailable_graph(initialized_repo, monkeypatch, as_json):
    def build_failure(*args):
        raise ContextlyError("graph unavailable")

    monkeypatch.setattr("contextly.commands.summary.ImportGraphBuilder.build", build_failure)
    result = runner.invoke(app, ["analyze", "--summary", *(["--format", "json"] if as_json else [])])

    assert result.exit_code == 1
    if as_json:
        assert json.loads(result.stdout) == {"error": "graph unavailable"}
    else:
        assert "graph unavailable" in result.stdout


def test_impact_explain_preserves_export_if_clipboard_fails(initialized_repo, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr("contextly.commands.impact.ExplainerEngine.explain", lambda *args: "Generated context")

    def clipboard_failure(*args):
        raise RuntimeError("clipboard busy")

    monkeypatch.setattr("pyperclip.copy", clipboard_failure)
    result = runner.invoke(app, ["impact", "auth", "--explain"])

    assert result.exit_code == 0, result.output
    assert "clipboard busy" in result.stdout
    export, = (initialized_repo / ".contextly/exports").rglob("*.md")
    assert export.read_text(encoding="utf-8") == "Generated context"


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_cli_transcript_redacts_credentials_and_caps_output(tmp_path, monkeypatch, platform):
    from contextly import main as entrypoint

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".contextly").mkdir()
    args = ["contextly", "probe", "--token", "fixture-secret", "--password=other-secret"]
    monkeypatch.setattr(entrypoint, "sys", SimpleNamespace(argv=args, platform=platform))
    monkeypatch.setattr(entrypoint, "app", lambda: None)
    monkeypatch.setattr(entrypoint.console, "export_text", lambda **kwargs: "x" * 52_000)

    entrypoint.main()

    exports = tmp_path / ".contextly/exports"
    transcript, = exports.rglob("*.md")
    output = transcript.read_text(encoding="utf-8")
    log = (tmp_path / ".contextly/debug.log").read_text(encoding="utf-8")
    assert "fixture-secret" not in log and "other-secret" not in log
    assert "--password=********" in log
    assert output == "x" * 50_000 + "\n...[Truncated: Exceeded 50KB limit]..."


def test_cli_diagnostics_keep_errors_on_stderr(capsys, monkeypatch):
    from contextly.core.diagnostics import DiagnosticsContext

    diagnostics = DiagnosticsContext()
    diagnostics.clear()
    try:
        diagnostics.add_error("Parser", "Required input failed")
        diagnostics.add_warning("Parser", "Warning fixture")
        diagnostics.add_info("Parser", "Info fixture")
        monkeypatch.setattr("sys.argv", ["contextly", "analyze"])
        diagnostics.report()
        standard = capsys.readouterr()
        assert "Required input failed" in standard.err
        assert "Warning fixture" not in standard.err and "Info fixture" not in standard.err
        assert not standard.out

        monkeypatch.setattr("sys.argv", ["contextly", "analyze", "--verbose"])
        diagnostics.report()
        verbose = capsys.readouterr()
        assert "Warning fixture" in verbose.err and "Info fixture" in verbose.err
        assert not verbose.out
    finally:
        diagnostics.clear()
