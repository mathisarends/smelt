# Benchmarks

Measure how fast Smelt runs.

## Compare latency

```bash
release=$(gh release view --json tagName --jq .tagName)
export CARGO_PROFILE_RELEASE_OPT_LEVEL=3 CARGO_PROFILE_RELEASE_LTO=off
export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16
uv run python -m scripts.benchmarks.check --base origin/main --release "$release" --wheels target/wheels --output check-times.json
uv run python -m scripts.benchmarks.edits --base origin/main --release "$release" --wheels target/wheels --output hook-times.json
```

Builds the base, the release and the committed `HEAD`, then times checks and the
commit hooks. The `latency` job runs the same comparison for each pull request.
Delete `target/wheels` after you change the compiler or its settings.

## Read a result

```text
| Workload | base | release | candidate | Budget | vs base | vs release |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| synthetic: full check | 0.233 | 0.235 | 0.360 | 0.350 | +0.127 s (+54.5%) | +0.125 s (+53.2%) |

- synthetic: full check exceeds 0.350s budget
- synthetic: full check regressed against base
- synthetic: full check regressed against release
```

The columns show median seconds. A comparison fails only when the increase exceeds
both a percentage and a time margin, which are set in
[latency.py](../../scripts/benchmarks/latency.py).

## Time an installed build

```bash
uv run python -m scripts.benchmarks.check --smelt old=../old/.venv/bin/smelt --smelt new=.venv/bin/smelt --output check-times.json
```

Skips the builds. The result does not fail unless you add `--enforce`.

## Read the history of main

```bash
git fetch origin latency-history
git show FETCH_HEAD:2026-12.jsonl | jq -r '[.timestamp, .commit, (.seconds["synthetic: full check"].candidate | sort | .[3])] | @tsv'
```

Each line holds the samples of one push to `main`.

## Measure vocabulary rules

```bash
uv run python -m scripts.benchmarks.vocabulary --modules 1000 --repeats 15
```

Prints the added cost of three [project rules](../project-rules.md) that search
names, strings and module paths.
