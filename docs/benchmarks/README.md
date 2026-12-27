# Smelt latency

The required `latency` job runs on Ubuntu for every pull request and push to
`main`. Publishing to PyPI also waits for a fresh run on the tag. A PR uses
its target commit as the base, a push uses the previous tip and a release
uses the tagged commit's first parent. The second reference comes from
GitHub's latest published full release. Missing references fail the job.

The job builds every revision with the same compiler and settings, and measures
all of them on the same runner. A push to `main` keeps its wheel in the Actions
cache, so a pull request usually compiles only the candidate. The job rotates
their order and discards a warm-up run. The check suite takes seven samples per
revision. The hook suite takes five fresh edits per scenario, including a
separate strict check after each test edit.

Both strict self-checks run on the candidate's source for every revision, each
under its own `smelt.yml` and base, because a revision knows only its own
rules. Growth of this repository then slows all of them alike, while a rule
added to the policy still counts against the candidate. If a revision's policy
rejects that source, for example because a layer has moved, the revision checks
its own checkout. The hook chains always run in each revision's own checkout.

## What fails

Each candidate median must stay within its budget. It must also pass both
relative comparisons. A comparison fails only when the increase exceeds
**both** the percentage and the time margin in its column.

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
| Overlapping parameter groups | 250 ms |
| Complete hook chain after a test, rule or core edit | 1,400 ms |

The new ceilings allow for runner variation across 20 successful main runs
through `a613e3af`. The parameter-group case retains its original limit. The
`context` ceiling rests on one run with a median of 17 ms. Starting Python
exceeds it.
Review changes to [the thresholds](../../scripts/benchmarks/latency.py) against
recorded runs. Inspect the native profiles in the `latency` artifact to locate
a regression.

## Reproduce a run

Use the base and release SHAs printed in the job summary to reproduce a
specific comparison. For a local branch with an up-to-date `origin/main`
and release tags, run these commands from the repository root.

```bash
release=$(gh release view --json tagName --jq .tagName)
export CARGO_PROFILE_RELEASE_OPT_LEVEL=3 CARGO_PROFILE_RELEASE_LTO=off
export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
uv run python -m scripts.benchmarks.check --base origin/main --release "$release" --output check-times.json
uv run python -m scripts.benchmarks.edits --base origin/main --release "$release" --output hook-times.json
```

The candidate defaults to committed `HEAD`. Both scripts accept the same
empty directory via `--installations` to share builds. Use a fresh directory
for a different set of revisions. A directory passed as `--wheels` holds one
wheel per commit, so later comparisons skip builds. Clear it after changing the
compiler or its settings.

## Project vocabulary

Run `uv run python -m scripts.benchmarks.vocabulary` to measure the cost of
scanning identifiers, strings and module paths on 1,000 generated modules.
Use `--modules` and `--repeats` to change the sample size. Both selections
load the same project rules and run a syntax check. The second selection
adds the three vocabulary checks. A temporary example must produce exactly
one finding from each selector before timing begins.

The script removes the example, warms both selections, alternates their
order for 15 pairs of full CLI runs and reports each median and the
difference in milliseconds. Both selections run with `SMELT_PROFILE=1`.
The `project_rules` median measures just the native project rules phase
in the second selection. Use a quiet machine to compare small deltas.
This optional benchmark runs separately from the required latency job.

## History

Completed `main` measurements, including regressions, go to the
[`latency-history` branch](https://github.com/mathisarends/smelt/tree/latency-history)
in monthly JSON Lines files. Each line contains the UTC timestamp, commit,
base, release tag and SHA, Actions run and attempt, and individual samples
in seconds. Self-check samples recorded before 2026-12-25 come from each
revision's own checkout. Only the separate history job on pushes to `main` can write them.
For example, read the full-check medians without switching branches.

```bash
git fetch origin latency-history
git show FETCH_HEAD:2026-12.jsonl | jq -r '[.timestamp, .commit, (.seconds["synthetic: full check"].candidate | sort | .[3])] | @tsv'
```
