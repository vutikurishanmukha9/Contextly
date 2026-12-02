"""Controlled repository changes with required source evidence at an equal budget."""
import json
from time import perf_counter
import tracemalloc

import pytest

from conftest import app, runner
from contextly.core.packer.engine import PackerEngine
from contextly.core.packer.focused import build_focused_pack
from test_focused_workflows import commit_all, git, write


BENCHMARKS = {
    "python-retry-fix": {
        "change": ("pkg/payments.py", "def should_retry(attempt):\n    return attempt <= 3\n"),
        "replacement": "return attempt < 3",
        "old": "return attempt <= 3",
        "context": {
            "worker/job.py": "from pkg.payments import should_retry as retry\n\ndef run_attempt(attempt):\n    return retry(attempt)\n",
            "tests/test_worker.py": "from pkg.payments import should_retry\n\ndef test_attempt_limit():\n    assert not should_retry(3)\n",
        },
        "expected": ("return attempt < 3", "return retry(attempt)", "assert not should_retry(3)"),
        "typescript": False,
    },
    "typescript-rounding-fix": {
        "change": ("packages/billing/amount.ts", "export function inCents(amount: number) {\n  return Math.floor(amount * 100);\n}\n"),
        "replacement": "return Math.round(amount * 100);",
        "old": "return Math.floor(amount * 100);",
        "context": {
            "packages/billing/index.ts": 'export { inCents as convert } from "./amount";\n',
            "packages/web/checkout.ts": 'import { convert } from "../billing";\nexport function charge(amount: number) {\n  return convert(amount);\n}\n',
            "tests/checkout.test.ts": 'import { convert } from "../packages/billing";\nexport function verifyRounding() {\n  return convert(1.125) === 113;\n}\n',
        },
        "expected": ("return Math.round(amount * 100);", "return convert(amount);", "return convert(1.125) === 113;"),
        "typescript": True,
    },
}


def measure(operation):
    tracemalloc.start()
    started = perf_counter()
    try:
        result = operation()
        return result, round((perf_counter() - started) * 1000), tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("scenario", sorted(BENCHMARKS))
def test_required_evidence_at_equal_budget(scenario, temp_repo, monkeypatch):
    fixture = BENCHMARKS[scenario]
    root = temp_repo
    git(root, "init", "-q")
    assert runner.invoke(app, ["init"]).exit_code == 0
    write(root, ".gitignore", ".contextly/\nPROJECT_CONTEXT.md\n")
    path, source = fixture["change"]
    # Include unrelated code typical of files serving multiple responsibilities.
    if fixture["typescript"]:
        ballast = "\n".join(f"export function housekeeping{i}() {{ return 'unrelated maintenance routine'; }}" for i in range(55))
    else:
        ballast = "\n".join(f"def housekeeping{i}():\n    return 'unrelated maintenance routine'\n" for i in range(55))
    changed = write(root, path, source + "\n" + ballast)
    for other_path, body in fixture["context"].items():
        if other_path.endswith("index.ts"):
            write(root, other_path, body)
        else:
            write(root, other_path, body + "\n" + ballast)
    base = commit_all(root)
    changed.write_text(source.replace(fixture["old"], fixture["replacement"]) + "\n" + ballast)
    monkeypatch.setattr("contextly.core.packer.engine._load_cached_tokenizer", lambda: None)
    engine = PackerEngine(root)
    budget = 500
    task = "retry attempt" if not fixture["typescript"] else "rounding checkout"
    focused, cold_ms, cold_peak = measure(lambda: build_focused_pack(
        engine, [root], "focused", task=task, diff_base=base, max_prompt_tokens=budget, standalone=True,
    ))
    warm, warm_ms, warm_peak = measure(lambda: build_focused_pack(
        engine, [root], "focused-warm", task=task, diff_base=base, max_prompt_tokens=budget, standalone=True,
    ))
    baseline, baseline_ms, baseline_peak = measure(lambda: engine.pack(
        [root], "baseline", max_tokens=budget, raw=True, task=task,
    ))

    expected = fixture["expected"]
    result = {
        "scenario": scenario, "budget": budget, "required_excerpts": len(expected),
        "file_level_found": sum(needle in baseline[3].read_text(encoding="utf-8") for needle in expected),
        "symbol_level_found": sum(needle in focused.prompt for needle in expected),
        "file_level_tokens": baseline[0], "symbol_level_tokens": focused.token_count,
        "cold_ms": cold_ms, "warm_ms": warm_ms, "baseline_ms": baseline_ms,
        "cold_traced_bytes": cold_peak, "warm_traced_bytes": warm_peak, "baseline_traced_bytes": baseline_peak,
        "warm_cache": json.loads(warm.manifest.read_text())["cache"],
    }
    print(json.dumps(result, sort_keys=True))
    assert result["warm_cache"]["parsed"] == 0 and result["warm_cache"]["hits"] > 0
    assert result["symbol_level_found"] == len(expected)
    assert result["symbol_level_found"] > result["file_level_found"]
    assert max(result["symbol_level_tokens"], result["file_level_tokens"]) <= budget
