# Contributing

[docs/vision.md](docs/vision.md) says what Smelt does and does not implement. The code
conventions are in `smelt.yml`; `uv run smelt check --changed` reports where your
change breaks one.

## Setup

You need Python 3.12+, [uv](https://docs.astral.sh/uv/) and Rust 1.98+ with
rustfmt, clippy and a platform linker.

```bash
uv sync --locked
uv run prek install
```

## Where things live

| What | Where |
| --- | --- |
| What a rule detects | `native/checker/rules/`, shared source facts in `native/checker/analysis/` |
| A rule's name, activation and documentation | `smelt/rules/<category>/`, registered in `smelt/rules/registry.py` |
| Configuration | `smelt/config/` and `native/checker/config/` |
| Rule selection, Git comparisons, reports and CLI | `smelt/engine/`, `smelt/diagnostics/`, `smelt/cli/` |
| `smelt check` and `smelt context` without Python | `native/command/` |
| The instructions of `smelt context` | `native/checker/guide.rs`, `native/checker/rules/guidance.rs` |

- `native/command/` must print the same report as the Python CLI. Change both
  together; `tests/cli/commands/test_check.py` compares them.
- Python runs `smelt context --verbose`, `--format json` without `--guide`, and
  every invocation that fails, to explain the error.
- The configuration has a Python and a Rust loader. After changing one, run
  `uv run python -m scripts.config_parity`.
- Read project files through `native/checker/vfs.rs` or `SourceStore`. A direct
  read sees unstaged content during a staged check.
- `docs/rules/`, `docs/integrations/`, `docs/schema/smelt.schema.json`,
  `docs/generated/README.pypi.md`, the JSON catalogs in `smelt/rules/` and the version in `smelt/__init__.py` are generated. Edit their sources, then run
  `uv run python scripts/generate.py`.

## Add or change a rule

1. Add a test with the failing example and one with a valid neighbor.
2. Implement the decision in the Rust core.
3. Describe the rule in a metadata class with a `RuleDoc` and register it.
   Set `before_edit=True` for decisions the author needs up front, such as a
   layer boundary or a public signature limit. All instructions remain available
   through `smelt context PATH --guide`. The guide prints `canonical`; give a rule
   whose instruction depends on the configuration a function in `guidance.rs`.
   A rule page has at most 300 words of prose, and `smelt check` enforces it.
4. Regenerate the documentation.

Name a rule `<family>/<finding>` after the problem, not the fix. Reuse a
qualifier: `redundant-`, `missing-`, `forbidden-`, `excess-`, `misplaced-`,
`duplicate-`, `unused-`, `prefer-<alternative>` or the suffix `-convention`. Set
`code = name`.

Ship library conventions as [static rule packs](docs/project-rules.md#ship-rules-with-a-library).
Keep names, imports, options and examples in the library wheel. Add reusable
selectors to Smelt as needed. Smelt Policy must work without packs.

Edit `.smelt/packs/*.py` and run `uv run python scripts/generate.py`
to refresh `smelt/packs/*.json`.

Keep built-in integrations under `integrations/<library>/` in `smelt/rules/`,
`native/checker/rules/` and `tests/rules/`. Set `integration` and `import_roots`
on the rule. Use `scope = "test"` for checks of tests. Shared analysis goes in
`native/checker/analysis/`. Retain published selectors, including `tests/` for
pytest checks. General rules that also understand a library stay in the core.

Use a library namespace such as `fastapi/` or `pydantic/` without repeating
the library in the finding. Packs declare their own namespace. Only built-in
families need entries in `Category` and `CATEGORIES` in `native/command/`.

Rules are off until `smelt.yml` names them or declares the policy they check
(`PolicyActivation`).

For each new or changed rule, decide whether it applies across the Python
projects that share [Smelt Policy](docs/policy.md). Enable broadly
applicable conventions in `smelt/policy/base.yml`. Smelt's own
`smelt.yml` extends that file, so fix the new findings in the same PR. List a
deviation in `smelt.yml` only when the PR explains it.
This repository configures Ruff separately in `pyproject.toml`.
Keep the CLI defaults independent of these decisions.

Published names stay taken. Record a renamed or removed rule in
`smelt/rules/renames.py` and `docs/upgrading.md`. That page covers only the path from
the last release; older steps stay readable at their release tag.

## Before you push

```bash
uv run pytest -n auto
uv run prek run --all-files
uv run smelt check --strict-coverage
```

While you work, `uv run smelt check --changed --base origin/main` checks only the
branch, and `--staged` checks the next commit. The
[Smelt skill](smelt/skills/smelt/SKILL.md) explains the commands and repairs.
A release also needs the distribution smoke tests that CI runs.

Add user-visible changes to [CHANGELOG.md](CHANGELOG.md) under `Unreleased`.

PR CI does not run every platform. For changes to paths, processes or Git access,
start the full matrix with `gh workflow run full.yml --ref <branch>`.
The required [latency check](docs/benchmarks/README.md) compares the candidate
with its base, the published release and fixed time budgets.

## Release

1. Bump the version in `pyproject.toml` and `Cargo.toml`, then run `uv lock`
   and `cargo check`.
   Move the `Unreleased` entries to a dated section, update the comparison links
   and the pins in `README.md`, `docs/04-agent-loop.md`, `docs/integrations.md`
   and `docs/upgrading.md`.
   Regenerate with `uv run python scripts/generate.py` and merge into `main`.
2. Tag the merge commit and push the tag: `git tag v0.8.0`, then
   `git push origin v0.8.0`. `release.yml` validates it and publishes to PyPI
   through Trusted Publishing, without a token.
3. Create the GitHub release from the changelog section:
   `gh release create v0.8.0 --verify-tag --notes-file release-notes.md`.

Never move a published tag. If the upload fails, rerun the failed job; changed
content needs a new version.
