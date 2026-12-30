# Agents, hooks and CI

Run Smelt from agent instructions, a commit hook and a CI job.

## Install

```bash
uv add --dev smelt-cli
```

Smelt runs on Python 3.12 to 3.15. Wheels exist for Linux and macOS on x86_64 and
ARM64 and for Windows on x86_64; other platforms build from source with Rust.

## Agent instructions

```md
Write code in the style of its neighbors. Then run `smelt check --changed` and
fix new findings.
Use `smelt explain <rule>` when unsure, then run focused tests. Stage the intended
changes and run `smelt check --staged` and `prek run --all-files`.
If a hook changes files or fails, inspect its output,
fix the cause, and rerun the checks until they pass. Review and stage any hook
changes before committing. Do not relax policy just to pass.
```

Add this to `AGENTS.md` or `CLAUDE.md`.

## prek hooks

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: smelt-staged
        name: smelt (new staged findings)
        entry: smelt check --staged
        language: python
        additional_dependencies: [smelt-cli==0.41.0]
        pass_filenames: false
        always_run: true
        require_serial: true
```

Run `prek install` once. The hook checks the Git index even with `--all-files`, so
keep a full `smelt check` in CI.

## Hook from the project environment

```yaml
- id: smelt-staged
  name: smelt (new staged findings)
  entry: uv run --frozen smelt check --staged
  language: system
  pass_filenames: false
  always_run: true
  require_serial: true
```

Use this if Smelt is already a dependency of the project. `style.third_party_reexports`
also needs it, because Smelt inspects only packages in its own environment.

## Hook from source

```yaml
- repo: https://github.com/mathisarends/smelt
  rev: v0.41.0
  hooks:
    - id: smelt-staged
```

Builds Smelt during installation, which needs Rust 1.98 or newer. Use `id: smelt`
for a full check.

## GitHub Actions

```yaml
- uses: astral-sh/setup-uv@v7
- run: uv sync --locked
- run: uv run --frozen smelt policy check --active
- if: ${{ !cancelled() }}
  run: uv run --frozen ruff check --no-fix --no-fix-only --output-format github
- if: ${{ !cancelled() }}
  run: uv run --frozen ruff format --check --output-format github
- if: ${{ !cancelled() }}
  run: uv run --frozen smelt check --format github
```

Keep the `policy check` step only if the project extends [Smelt Policy](policy.md).

## Without a project environment

```yaml
- uses: astral-sh/setup-uv@v7
- run: uvx prek run --all-files --show-diff-on-failure
- run: uvx --from smelt-cli==0.41.0 smelt check --format github
```

Pin the same version as in the hook.

## Code scanning

```yaml
- run: uvx --from smelt-cli==0.41.0 smelt check --format sarif > smelt.sarif || true
- uses: github/codeql-action/upload-sarif@v3
  with:
    sarif_file: smelt.sarif
```

`|| true` lets the upload run when there are findings.
