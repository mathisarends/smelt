# Smelt Policy

Use `uv run smelt verify` for one read-only check of the project. Ruff handles
formatting, import ordering and common Python mistakes. Smelt checks architecture,
API contracts and test conventions. Both tools read their own configuration.

One `extends` in `smelt.yml` can adopt both tools' conventions. Smelt Policy
links to the shared Ruff settings and `smelt policy sync` writes native TOML
for editors. The files are versioned with the CLI. A dependency upgrade alone
changes no project file.

Smelt itself extends the packaged [base.yml](../smelt/policy/base.yml) and
[ruff.toml](../smelt/policy/ruff.toml) directly. It needs no synchronized copies.

## Adopt

1. Install Smelt with Ruff in your project. Run `uv run smelt init` if you
   need a starter `smelt.yml`.

   ```console
   uv add --dev "smelt-cli[policy]"
   ```

2. Extend the base in `smelt.yml`. Keep the project's roots,
   layers and other local choices. In a uv workspace, do this at the root.

   ```yaml
   # smelt.yml
   version: 5
   extends: [.smelt/base.yml]
   ```

3. Synchronize the files. Inspect the sources and local settings, delete the
   [redundant ones](#redundant-settings), then check the whole project.

   ```console
   uv run smelt policy sync
   uv run smelt policy show
   uv run smelt verify
   ```

   Commit `.smelt/base.yml`, `.smelt/ruff.toml` and the generated `ruff.toml`
   with `smelt.yml`. Put project choices such as `ruff: {line-length: 100}`
   in YAML and rerun `sync` after edits. Use `smelt policy check` to check
   the files alone and `smelt check` to run Smelt on its own.

### Existing Ruff projects

If you already maintain native settings, keep them and extend the shared
file there. Smelt leaves that configuration in place.

```toml
# pyproject.toml
[tool.ruff]
extend = ".smelt/ruff.toml"
```

In `.ruff.toml` or `ruff.toml`, put the `extend` line at the top level.
Keep local options in that file. To switch to YAML, move the options to
`ruff` in `smelt.yml`, remove the local Ruff table or file, then run
`smelt policy sync` and review the generated `ruff.toml`.

## CI and hooks

Run `smelt verify` once in CI, as a step or as a hook. Both take every tool from
the project's lockfile.

**As a step**, when CI does not run the project's hooks. Findings appear as
annotations in the pull request. Add this after checkout and uv setup:

```yaml
- run: uv sync --locked
- run: uv run --frozen smelt verify --format github
```

**As a hook**, when CI already runs `prek run --all-files` or pre-commit. The same
check then also runs before each commit. Add one local hook:

```yaml
repos:
  - repo: local
    hooks:
      - id: smelt-verify
        name: smelt verify
        entry: uv run --frozen smelt verify
        language: system
        pass_filenames: false
        always_run: true
        require_serial: true
```

The hook replaces separate hooks for Ruff, formatting and Smelt. Keep a Ruff hook
with `--fix` only if commits should apply fixes. `always_run` matters: an edited
copy can fail the check without a changed Python file. The hook reads the working
tree, including unstaged edits. Change the entry to
`uv run --frozen smelt verify --staged` to check the complete
[Git index](cli.md#smelt-policy-and-verification), including the exact
versions of partially staged files. Stage any updated policy files too.

You do not need both. A CI job with the step and the hook checks everything twice.
If the full check is too slow for each commit, use the step in CI and the
[staged hook](integrations.md#prek-hooks) locally.

The base enables `architecture/uncovered-source`, so strict coverage is always on.
Neither `smelt verify` nor `smelt check` needs `--strict-coverage`.

## Smelt settings

The base enforces strict coverage, module-level import cycles and
deny-by-default third-party imports for layers.
Use `version: 5`. In a workspace, the root default also reaches layers declared
by members. A member can override the default and an individual layer can
override its member. When migrating a layer with a deny list, give it
`third_party: {default: allow, deny: [requests]}` to keep that behavior.
A project adds what only it knows: its
roots, test layout, layers, package APIs and exception base:

```yaml
version: 5
extends: [.smelt/base.yml]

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
```

Replace `app.orders` with the package that owns the public API. If you have
no such package, omit the `architecture` block above.
`layout: mirror` enables `tests/misplaced-test`.

The following rules stay dormant until the project supplies the missing
settings. `smelt config show` lists the rules and what each one needs.

| Rule | Runs once the project declares |
| --- | --- |
| `api/excess-package-import-paths` | `min_imports_to_bundle` in a package API |
| `api/missing-facade-export` | `min_importers_to_export` in a package API |
| `docs/excess-paragraph-words` | A paragraph limit, for example `rules: {docs/excess-paragraph-words: {max: 75}}` |
| `modeling/prefer-domain-exception` | `style.errors`, or `errors` in a package override |
| `modeling/prefer-project-base-class` | `style.bases`, or `bases` in a package override |

Project settings take precedence over the base. Put `.smelt/base.yml` first
when composing several bases. An option like `{max: 3}` preserves a prior
`off`. Use `{state: on, max: 3}` to enable that rule explicitly.
Mappings such as
`style.imports` merge key by key. A plain list replaces the inherited list;
`{extend: [...]}` [adds to it](configuration.md#adding-to-an-inherited-list).

### Deviations

| Project convention | Entry |
| --- | --- |
| Absolute imports | `style: {imports: {style: absolute}}` |
| More forbidden module names | `style: {forbidden_names: {extend: [manager, managers]}}` |
| No postponed annotations | `style: {future_annotations: forbid}` |
| `isinstance` chains for type dispatch | `style: {type_dispatch: {style: allow}}` |
| Longer agent instructions | `rules: {docs/excess-instruction-words: {max: 350}}` |
| Conditions with up to five terms | `rules: {complexity/excess-boolean-terms: {max: 5}}` |
| A module that owns a wire format | A reasoned `ignore` entry for `typing/untyped-dict-return`, `typing/untyped-dict-field` and `pydantic/mutable-field-in-frozen-model` |

The rows for postponed annotations and type dispatch replace the conventions
that enable `typing/redundant-future-annotations` and
`idioms/prefer-match-type-dispatch`. They need no `off` entry.

### Redundant settings

`smelt policy show` marks settings that a base or a default already provides:

```text
Smelt   smelt.yml
  extends .smelt/base.yml
  rules.idioms/forbidden-broad-suppress = "on"  (redundant)
  rules.docs/excess-instruction-words.state = "on"  (redundant)
  rules.docs/excess-instruction-words.max = 350
Redundant settings: 2. Each repeats a base or a default. Without them, the resolved policy stays the same.
```

You can delete all of them together. Keep one if it should hold even after the
base changes. For workspace members, the command lists the `rules` entries that
repeat the root. It leaves out `project`, because roots and packages describe the
repository, and `rules` inside `overrides`, because their inherited value depends
on the module.

### Conditions

The shared policy allows three terms in a condition. The default of
`complexity/excess-boolean-terms` is five. Each operand of `and` and `or`
counts once, and so does a call or a comparison.

```python
# Four terms
if depth == 0 or path is None or path.name != "__init__.py" or module in seen:
    return False

# Three terms
is_package = path is not None and path.name == "__init__.py"
if depth == 0 or not is_package or module in seen:
    return False
```

Name the terms that answer one question, or return early for a separate case.
A name is computed before the condition. Where a term has a side effect or
relies on an earlier term, use an early return or a function instead. Do not
split into names that only repeat the expression.

### Pytest cases

The shared policy enforces these four pytest conventions.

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

No rule requires a docstring. Write one on an interface only for what the
signature cannot say, such as errors, the meaning of `None`, ordering or units.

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

### Declaring Ruff options in YAML

A project can keep Ruff options in a top-level `ruff` mapping in `smelt.yml`
or a local base. Use the same keys as in a standalone `ruff.toml`, without
the `tool.ruff` prefix. For example, a team base can set these options:

```yaml
ruff:
  line-length: 88
  lint:
    select: [E, F, BLE]
  format:
    quote-style: double
```

In the project, inherit those settings and add a local check:

```yaml
version: 5
extends: [team.yml]
project: {root_packages: [app]}
ruff:
  lint:
    extend-select: [T20]
```

Run `smelt config show --format ruff` to print the resulting TOML without
writing files. Use `smelt config show --sources` to trace individual settings.
Mappings merge by key and lists replace inherited lists. Paths are relative
to the project root. Ruff resolves any native `extend` in the TOML and
validates its own option names and rule selectors. `smelt check` stays
independent of Ruff.

### Synchronizing the editor

With the YAML example above, run `smelt policy sync` beside `pyproject.toml`.
Commit the generated `ruff.toml` at the project root. Editors, native Ruff
commands and `smelt verify` discover the same file. A project with its own
team base needs no bundled copies. A workspace synchronizes at its root.
Nested Ruff configuration files still follow Ruff's normal discovery rules.

After changing the YAML, run `smelt policy sync` again. Both `smelt policy check`
and `smelt verify` report a missing or stale file without writing it.
Run `smelt verify` to validate option names and selectors with the installed Ruff.

If you already maintain `.ruff.toml`, `ruff.toml` or `[tool.ruff]`, keep using
those settings or move them to YAML before synchronizing. Even `--force`
cannot replace or hide your own native settings. When removing the last
`ruff` section, remove the generated file as well.

### Shared defaults

[ruff.toml](../smelt/policy/ruff.toml) requires Ruff 0.16.0 or newer. Earlier
versions can report `BLE001` even when a handler logs `exc_info=True`.
Use the locked Ruff in local hooks and CI. If a separate ruff-pre-commit hook
is pinned, upgrade its revision with the lock.

Ruff orders imports. Smelt checks import style in source packages and
the dot limit in tests and test support. With those test roots declared,
there is no need to add `TID252`. The base uses 88 columns and allows
`print` in scripts and command-line programs. `RUF001` to `RUF003` accept `×`,
as in `1920 × 1080`. They still report the en dash, which is easy to mistake for
the hyphen of an option or a range in code.

A project adds its deviations with the settings that extend a list:

```toml
[tool.ruff]
extend = ".smelt/ruff.toml"

[tool.ruff.lint]
extend-select = ["T20"]
ignore = ["PLR0911"]

[tool.ruff.lint.extend-per-file-ignores]
"scripts/**" = ["T20"]
```

`select` replaces the inherited rule selection. With managed copies,
`smelt verify` fails if the replacement drops shared selectors. It names
the file and line, shows examples and suggests how to keep local additions.
`smelt policy sync` and `smelt policy show` give the same advice without
changing Ruff settings or failing the command.

For example, replace `select = ["E4", "F", "ANN"]` with
`extend-select = ["ANN"]`. The base already selects `E` and `F`. If a file
already has `extend-select`, keep its entries and add `ANN` there.
If the base covers every entry, delete `select`.

Smelt follows the root Ruff configuration's `extend` chain and compares
selectors, including broader prefixes and `ALL`. It counts local
`extend-select` entries and leaves explicit `ignore` choices alone.
Ruff still checks the project with its current settings.

`per-file-ignores` replaces the shared file exceptions. Smelt suggests
`extend-per-file-ignores` and allows a deliberate replacement.
To restore a check ignored for a path, `extend-select` is insufficient.
If you deliberately replace `per-file-ignores`, retain the other exceptions
you need and review that table on every upgrade.

### Tests

The base allows unused arguments and long lines under `tests/`. In
`test_*.py` and `*_test.py` there, pytest supplies arguments by name, so
the base skips `FBT001`. Keep `FBT003` for positional booleans at call sites.
These are filename patterns. They include helpers defined in a test file.
For other test layouts, match the same files as your Smelt test roots.

Prefer a completion signal with a timeout. When a system offers no signal,
use a deadline around the loop. Ruff's `ASYNC110` reports even bounded
polling, so the same test files use Smelt's `tests/unbounded-wait` with
`polling_loops: true`. Keep that rule enabled. It checks single-sleep
asyncio loops over visible state and negated no-argument predicates.
It cannot establish every deadline, follow arbitrary callbacks or cover
other async libraries. Separate support modules retain Ruff's check.

### Optional dependencies

Smelt follows unconditional imports from protected entry points. First
remove unnecessary eager re-exports. When an SDK must **always** load
lazily, this Ruff setting allows local imports of that SDK under `PLC0415`
and reports module-level imports of it instead.

```toml
[tool.ruff.lint]
extend-select = ["TID253"]

[tool.ruff.lint.flake8-tidy-imports]
banned-module-level-imports = ["sounddevice"]
```

An adapter may legitimately import the SDK at module level if only the
optional operation loads the adapter. In that case the project-wide ban
would be too broad. Keep the exception at the one import that must be lazy,
for example `from .audio import play  # noqa: PLC0415 -- needs the audio extra`.
Smoke-test the protected entry point without the extra installed.

### Protocol parameters

If a keyword belongs to the interface, removing or renaming it to satisfy
`ARG002` can break callers. When the project owns the Protocol and wants
explicit inheritance, use `@override`. A Protocol without empty slots can
give a slotted dataclass a `__dict__` again. Check its other bases as well.

```python
from dataclasses import dataclass
from typing import Protocol, override


class Signer(Protocol):
    """Sign a request for the given transport."""

    __slots__ = ()

    def sign(self, request: str, transport: str) -> str:
        """Return the signed request."""
        ...


@dataclass(frozen=True, slots=True)
class Echo(Signer):
    @override
    def sign(self, request: str, transport: str) -> str:
        return request
```

For a structural implementation of an external Protocol, preserve its public
keywords and object layout. Use a reasoned exception on the affected method
if needed. Do not add a runtime base solely to silence a linter.

## Moving existing copies

Smelt keeps updating managed `smelt.base.yml` and `ruff.base.toml` in place.
To switch an existing project, review local edits and move both files together.
Create `.smelt/` first if it does not exist.

```console
git mv smelt.base.yml .smelt/base.yml
git mv ruff.base.toml .smelt/ruff.toml
```

Update the Smelt `extends` path as in [Adopt](#adopt) and any hand-written
Ruff `extend` as in [Existing Ruff projects](#existing-ruff-projects).
For intermediate files, use paths relative to those files.
Run `uv run smelt policy sync` to adjust Ruff's test patterns, then
`uv run smelt verify`. Commit both copies and the updated settings together.
A workspace shares one pair at its root. Keep any existing `.smelt/debt.json`.

## Upgrade

Update the Smelt dependency and lockfile, run `uv run smelt policy sync`,
review the diff and run `uv run smelt verify`. Commit the changed files with the
lockfile. Local settings belong in the files that extend the copies.

`sync` also raises the version in the schema line of `smelt.yml`, in the root and
in every workspace member. Editors use that line to check the file. `smelt policy
check` and `smelt verify` report a line that names another version. A local schema
path and another host stay as they are. A URL tracking `main` keeps tracking
`main` at the new path `docs/schema/smelt.schema.json`.

Projects that use the former `house-policy` package follow the
[migration steps](../CHANGELOG.md#move-from-house-policy-to-smelt-policy).
