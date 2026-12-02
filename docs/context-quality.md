# Context quality benchmark

The benchmark compares focused packing with the existing file-level raw packer. Both receive the same task and a 500-token limit using Contextly's local character estimator. The focused pack also receives the base commit and can select source ranges.

## Reproduce the comparison

From `cli/`, install the development dependencies and run:

```bash
python -m pytest -q -s tests/test_pack_benchmark.py
```

Each test creates a local Git repository, commits a baseline, and applies a small fix. Unrelated functions share the same files as the target code. The required evidence is the changed logic, a caller, and the test that exercises the change. Tests require improved evidence recall at the same budget and zero reparses on the warm focused run.

## Observed results

| Scenario | File-level evidence | Focused evidence | File-level tokens | Focused tokens | Warm cache |
| --- | ---: | ---: | ---: | ---: | --- |
| Python retry limit | 0/3 | 3/3 | 249 | 271 | 4 hits, 0 reparses |
| TypeScript billing rounding through a re-export | 0/3 | 3/3 | 292 | 499 | 5 hits, 0 reparses |

The test prints elapsed time and traced Python memory for cold and warm focused packs and the baseline. These are two controlled fixtures. The results measure recovery of known excerpts and cache reuse within the test process. Production-scale latency and downstream AI task success need a broader benchmark.
