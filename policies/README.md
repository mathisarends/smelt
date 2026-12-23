# house-policy

Shared Smelt and Ruff settings for the maintainer's Python projects. The package
is not part of the `smelt` distribution, so Smelt itself ships no preset; a
project opts in by installing it and extending its files. Smelt's own `smelt.yml`
extends the same base from this directory.

Smelt leaves to Ruff what Ruff can check. A project therefore takes both
settings, and it keeps a copy of them in its repository. The conventions can be
read there, and an upgrade shows every change in the diff.

## Adopt

The copies and the workflow need release 0.34.0 or newer.

1. Install the policy from the same release as Smelt. The development branch can
   name rules that an older CLI does not recognize.

   ```toml
   [dependency-groups]
   dev = ["house-policy", "ruff", "smelt-cli==0.34.0"]

   [tool.uv.sources]
   house-policy = { git = "https://github.com/mathisarends/smelt", tag = "v0.34.0", subdirectory = "policies" }
   ```

2. Run `uv run house-policy sync` in the directory of `pyproject.toml`. It writes
   `smelt.base.yml` and `ruff.base.toml`. Commit both, and never edit them.
3. Extend the copies, with only the project's own entries beside them:

   ```yaml
   # smelt.yml
   version: 4
   extends: [smelt.base.yml]
   ```

   ```toml
   # pyproject.toml
   [tool.ruff]
   extend = "ruff.base.toml"
   ```

4. Call the shared workflow in CI. It installs the versions from `uv.lock`:

   ```yaml
   # .github/workflows/ci.yml
   jobs:
     style:
       uses: mathisarends/smelt/.github/workflows/style.yml@v0.34.0
   ```

   Outside GitHub, or beside other steps, run its commands directly:

   ```console
   uv run ruff check
   uv run ruff format --check
   uv run smelt check --fail-on warning
   uv run house-policy sync --check
   ```

   The last one fails when a copy was edited or does not match the installed
   release.

Keep `ruff.base.toml` beside `pyproject.toml`: Ruff resolves the folders in it
relative to the file. `extends: [pkg:house_policy/base.yml]` reads the Smelt
settings from the installed package, without a copy.

## Smelt settings

The base reports every rule as an error. It also sets the style conventions,
module-level import cycles and deny-by-default third-party imports for layers,
so the project needs `version: 4`. A project adds what only it knows: its
roots, test layout, layers, package APIs and exception base. Three rules read
that project policy, so the base cannot enable them:

```yaml
version: 4
extends: [smelt.base.yml]

project:
  source_roots: [.]
  root_packages: [app]
  test_roots: [tests]

architecture:
  packages:
    orders:
      match: app.orders
      min_imports_to_bundle: 3
      min_importers_to_export: 2

tests:
  layout: mirror

style:
  errors: {base: app.errors.AppError}

rules:
  api/excess-package-import-paths: error
  api/missing-facade-export: error
  modeling/prefer-domain-exception: error
```

Replace `app.orders` with the package that owns the public API. If you have
no such package, omit the `architecture` block above and both `api/` rules.
`layout: mirror` runs `tests/misplaced-test` as an error.

Project settings take precedence over the base. Mappings such as
`style.imports` merge key by key. Lists replace inherited lists.

### Deviations

| Project convention | Entry |
| --- | --- |
| Absolute imports | `style: {imports: {style: absolute}}` |
| No postponed annotations | `style: {future_annotations: forbid}` and `rules: {typing/redundant-future-annotations: off}` |
| `isinstance` chains for type dispatch | `style: {type_dispatch: {style: allow}}` and `rules: {idioms/prefer-match-type-dispatch: off}` |
| Longer agent instructions | `rules: {docs/excess-instruction-words: {severity: error, max: 350}}` |
| A module that owns a wire format | A reasoned `ignore` entry for `typing/untyped-dict-return`, `typing/untyped-dict-field` and `pydantic/mutable-field-in-frozen-model` |

The base enables the rules in the second and third rows. Without their policy
the configuration is invalid, so a project that changes the root policy also
turns off its rule. A package override with `style: allow` needs no rule entry.

### Pytest cases

The shared policy reports four test conventions as errors.

- `tests/missing-case-id` asks for scenario names when at least two unnamed
  rows contain only containers. Single-column strings and bytes longer than
  100 characters or bytes also qualify. Use `pytest.param(..., id="empty")`.
- `tests/redundant-parametrization` flags a single fixed scalar that can be
  moved into the test.
- `tests/parameter-dependent-branch` also checks conditional literal
  expectations (`expected_values: true`). Put each expected value beside
  its input and keep independent parameters separate.
- `tests/bundled-exception-cases` asks for separate cases when a series of
  independent `pytest.raises` blocks would stop at the first failure.

### Comments and docstrings

| Kept | Reported |
| --- | --- |
| License headers, shebang and encoding lines | Every other `#` comment, also in interfaces |
| Tool directives such as `# type: ignore[...]`, suppressions with their reason | Links and issue references |
| Docstrings of Protocols, abstract classes and their abstract methods | Every other docstring, module docstrings included |

For Pydantic inputs, put editor help in `Field(description=...)`. Use
`ConfigDict(json_schema_extra={"description": ...})` for a description of
the whole object. Neither requires a docstring exception.

A CLI that prints its module `__doc__` needs an exception for that file:

```yaml
ignore:
  - rule: layout/module-docstring-convention
    paths: [app/cli.py]
    reason: argparse prints the module docstring as help.
```

### Broad exception handlers

The Smelt settings do not ask for a comment at a broad `except`: a comment does
not make a swallowed error visible. `BLE001` in the Ruff settings reports
`except Exception` unless the handler raises again or logs the traceback.

`contextlib.suppress(Exception)` hides an error in the same way, and Ruff does not
report it. `idioms/forbidden-broad-suppress` does.

## Ruff settings

[ruff.toml](house_policy/ruff.toml) selects the rules, sets the line length to 88
and allows unused arguments and long lines in tests. It leaves relative imports
(`TID252`) to the Smelt settings and does not report `print` (`T20`), which is
valid in scripts and command-line programs.

A project adds its deviations with the settings that extend a list:

```toml
[tool.ruff]
extend = "ruff.base.toml"

[tool.ruff.lint]
extend-select = ["T20"]
ignore = ["PLR0911"]

[tool.ruff.lint.extend-per-file-ignores]
"scripts/**" = ["T20"]
```

`select` and `per-file-ignores` replace the shared lists completely. Do not use
them in a project.

## Upgrade

When upgrading, update the CLI version, the policy tag and the tag of the
workflow together, then run `uv lock` and `uv run house-policy sync`. The diff
of the copies shows the new conventions. To try unreleased rules, install both
packages from the same development revision.
