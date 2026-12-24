# House Policy for Smelt and Ruff

Shared Smelt and Ruff settings for the maintainer's Python projects. The package
is not part of the `smelt` distribution, so Smelt itself ships no preset; a
project opts in by installing it and extending its files. Smelt's own `smelt.yml`
extends the same base from this directory.

Ruff handles formatting, import ordering and common Python mistakes. Smelt
checks the project's architecture, API contracts and test conventions. Keep
both settings in the repository so the diff shows each change on upgrade.

Use `uv run house-policy sync` to copy the settings and
`uv run house-policy sync --check` to check the copies. To lint code, run
`uv run smelt check --fail-on warning` and `uv run ruff check`.

## Adopt

The copies and the workflow need release 0.34.0 or newer.

1. Install the policy from the same release as Smelt. The development branch can
   name rules that an older CLI does not recognize.

   ```toml
   [dependency-groups]
   dev = ["house-policy", "ruff>=0.16.0", "smelt-cli==0.34.0"]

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

The base selects errors, strict coverage through `architecture/uncovered-source`,
module-level import cycles and deny-by-default third-party imports for layers.
Use `version: 4`. In a workspace, the root default also reaches layers declared
by members. A member can override the default and an individual layer can
override its member. When migrating a layer with a deny list, give it
`third_party: {default: allow, deny: [requests]}` to keep that behavior.
A project adds what only it knows: its
roots, test layout, layers, package APIs and exception base:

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
```

Replace `app.orders` with the package that owns the public API. If you have
no such package, omit the `architecture` block above.
`layout: mirror` runs `tests/misplaced-test` as an error.

The base also sets rules that read such project policy. Each one stays dormant
until the project declares its policy, and then reports an error without an
entry of its own. `smelt config show` names the dormant rules and what they
wait for:

| Rule | Runs once the project declares |
| --- | --- |
| `api/excess-package-import-paths` | `min_imports_to_bundle` in a package API |
| `api/missing-facade-export` | `min_importers_to_export` in a package API |
| `modeling/prefer-domain-exception` | `style.errors`, or `errors` in a package override |

Project settings take precedence over the base. Mappings such as
`style.imports` merge key by key. A plain list replaces the inherited list;
`{extend: [...]}` [adds to it](../docs/configuration.md#adding-to-an-inherited-list).

### Deviations

| Project convention | Entry |
| --- | --- |
| Absolute imports | `style: {imports: {style: absolute}}` |
| More forbidden module names | `style: {forbidden_names: {extend: [manager, managers]}}` |
| No postponed annotations | `style: {future_annotations: forbid}` |
| `isinstance` chains for type dispatch | `style: {type_dispatch: {style: allow}}` |
| Longer agent instructions | `rules: {docs/excess-instruction-words: {severity: error, max: 350}}` |
| A module that owns a wire format | A reasoned `ignore` entry for `typing/untyped-dict-return`, `typing/untyped-dict-field` and `pydantic/mutable-field-in-frozen-model` |

The rows for postponed annotations and type dispatch replace the policy that a base rule checks, so
`typing/redundant-future-annotations` and `idioms/prefer-match-type-dispatch`
become dormant. They need no `off` entry.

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

[ruff.toml](house_policy/ruff.toml) requires Ruff 0.16.0 or newer. Earlier
versions can report `BLE001` even when a handler logs `exc_info=True`.
Use the locked Ruff in local hooks and CI. If a separate ruff-pre-commit hook
is pinned, upgrade its revision with the lock.

Ruff orders imports. Smelt checks import style in source packages and
the dot limit in tests and test support. With those test roots declared,
there is no need to add `TID252`. The base uses 88 columns and allows
`print` in scripts and command-line programs.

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

`select` and `per-file-ignores` replace the shared lists completely.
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

## Upgrade

When upgrading, update the CLI version, the policy tag and the tag of the
workflow together, then run `uv lock` and `uv run house-policy sync`. The diff
of the copies shows the new conventions. To try unreleased rules, install both
packages from the same development revision.
