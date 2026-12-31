# Smelt latency

The required Ubuntu `latency` job compares each candidate with GitHub's latest
full release and a base commit. Pull requests use the target commit, pushes to
`main` use the previous tip and PyPI releases use the tag's first parent.
Both references are required.

All revisions share a runner and compiler settings. After warm-up, CI rotates
their order for seven check samples and five fresh edits per hook scenario.
Each revision checks the candidate's source under its own policy, falling back
to its own checkout if incompatible. Hooks always use their own checkout.

## What fails

A median fails above its budget or when the increase against either
reference exceeds **both** margins in that column.

| Suite | Against base | Against release |
| --- | --- | --- |
| Checks | 25% and 100 ms | 15% and 20 ms |
| Hooks and post-edit strict check | 25% and 350 ms | 15% and 100 ms |

| Workload | Budget |
| --- | ---: |
| Strict self-check, including after a test edit | 500 ms |
| Full check of 1,000 modules and their tests | 350 ms |
| `smelt context` for a planned module of the same project | 100 ms |
| Staged or changed edit of the same project | 600 ms |
| Duplicate functions | 250 ms |
| Complete hook chain after a test, rule or core edit | 1,400 ms |

Inspect native profiles in the `latency` artifact. Check
[threshold changes](../../scripts/benchmarks/latency.py) against recorded runs.
Most ceilings account for variation across 20 successful runs through
`a613e3af`. The duplicate-function workload keeps the previous 250 ms budget. The `context` limit
rests on one run with a 17 ms median.

## Reproduce a run

Run from the root with updated tags and `origin/main`. For an exact comparison,
substitute the base and release SHAs from the job summary.

```bash
release=$(gh release view --json tagName --jq .tagName)
export CARGO_PROFILE_RELEASE_OPT_LEVEL=3 CARGO_PROFILE_RELEASE_LTO=off
export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
uv run python -m scripts.benchmarks.check --base origin/main --release "$release" --output check-times.json
uv run python -m scripts.benchmarks.edits --base origin/main --release "$release" --output hook-times.json
```

The candidate defaults to committed `HEAD`. Share a fresh `--installations`
directory per revision set. Clear cached `--wheels` after changing the
compiler or its settings.

## Project vocabulary

The optional vocabulary benchmark measures the extra cost of checking
identifiers, strings and module paths. It alternates paired CLI runs.
Both selections load identical rules and check syntax. One also runs
the three vocabulary checks. A temporary example must trigger each selector
exactly once before timing.
The `project_rules` median isolates the native phase with all three checks.

```bash
uv run python -m scripts.benchmarks.vocabulary --modules 1000 --repeats 15
```

## History

The [`latency-history` branch](https://github.com/mathisarends/smelt/tree/latency-history)
stores monthly `main` samples in seconds, including regressions. Before
2026-12-25, self-checks used each revision's checkout. Read full-check medians
without switching branches.

```bash
git fetch origin latency-history
git show FETCH_HEAD:2026-12.jsonl | jq -r '[.timestamp, .commit, (.seconds["synthetic: full check"].candidate | sort | .[3])] | @tsv'
```
