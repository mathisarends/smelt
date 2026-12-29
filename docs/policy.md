# Smelt Policy

Smelt Policy is an optional [base configuration](../smelt/policy/base.yml)
for projects that share Python conventions. Each repository commits a copy,
extends it in `smelt.yml` and keeps local choices there. Updating the CLI
alone leaves the copy unchanged. Smelt itself extends the packaged base directly.

Projects that enforce FastAPI, FastAPI Canon or Dishka conventions should
[load the corresponding packs](upgrading.md#move-library-checks-to-project-rules)
and keep rule activations in their own settings.

If you used `smelt verify`, follow the [upgrade guide](upgrading.md#run-ruff-separately)
to keep your project's Ruff configuration and checks. See
[Using Smelt with Ruff](ruff.md) for examples where a proposed change can
trigger a finding from the other tool.

## Adopt

1. Install Smelt and copy the base. In a uv workspace, run these commands
   at the root.

   ```console
   uv add --dev smelt-cli
   uv run smelt policy sync
   ```

2. Run `uv run smelt init` if you need a starter `smelt.yml`. Commit
   `.smelt/base.yml` and extend it in `smelt.yml`, keeping the project's
   roots, layers and other local settings.

   ```yaml
   version: 5
   extends: [.smelt/base.yml]
   ```

3. Inspect the sources and local settings. Review inherited layer defaults
   before changing imports and remove [redundant settings](#redundant-settings)
   where appropriate. Check the policy and the code separately.

   ```console
   uv run smelt policy show
   uv run smelt policy check --active
   uv run smelt check
   ```

## Package APIs and type aliases

The base prefers imports from an existing package API. Each project decides
whether to expand that API, route every re-export through intermediate
packages, reserve `__all__` for initializers or adopt `type` statements.
Re-exports can introduce import cycles. Named aliases can change published
schemas. Enable the conventions you want in your own `smelt.yml`.

```yaml
rules:
  api/deep-reexport: on
  api/misplaced-dunder-all: on
  meta/uncovered-package-facade: on
  typing/prefer-type-statement: on
```

The base explicitly switches off `meta/uncovered-package-facade` because the
CLI enables it by default. To set a threshold as well, use
`{state: on, max: 3}`. After syncing, run a full `smelt check` and review
old exceptions for these rules. Remove an exception only if the underlying
convention no longer applies or the code now satisfies it.

## CI and hooks

Use the project's lockfile to run the same checks locally and in CI.

```yaml
- run: uv sync --locked
- run: uv run --frozen smelt policy check --active
- if: ${{ !cancelled() }}
  run: uv run --frozen smelt check --format github
```

`smelt policy check` reports a missing, modified or outdated base and stale
schema lines. `--active` also checks that the root configuration loads
the copy. A chain of local bases is fine.
`smelt check` reports code findings. The base enables
`architecture/uncovered-source`, so strict coverage is already on.

When `.agents/skills/smelt/VERSION` exists, `smelt policy check` compares
both the version and the text of `SKILL.md` with the bundled skill.
LF and CRLF line endings are equivalent. Back up local edits before running
`smelt skill install --force`. If `SKILL.md` is missing, move the incomplete
directory aside and run `smelt skill install`. Policy sync leaves skills alone.

For a faster commit check, use the [staged hook](integrations.md#prek-hooks)
and keep the full checks in CI. If your project uses Ruff, configure it
independently and run its [lint and format checks](integrations.md#github-actions)
as separate steps.

### Isolated tools

To keep Smelt outside the application lockfile, use the same pinned CLI for
the check, sync and hook. For example, with `SMELT_VERSION` set to the
version your project uses, run the following in a POSIX shell.

```console
uvx --from "smelt-cli==$SMELT_VERSION" smelt policy check --active
uvx --from "smelt-cli==$SMELT_VERSION" smelt check
```

Ensure the isolated environment contains any dependencies needed to resolve
imports during checks.

## Smelt settings

The base enforces strict coverage, module-level import cycles and
deny-by-default third-party imports for layers.
Use `version: 5`. In a workspace, the root default also reaches layers declared
by members. A member can override the default and an individual layer can
override its member. When migrating a layer with a deny list, give it
`third_party: {api: {default: allow, deny: [requests]}}` to keep that behavior.
Check `smelt policy show` for layers inheriting the default. A single
`default_third_party: deny` can account for many indirect import findings.
For an outer layer that may use any installed package, set `third_party: {api: allow}`.
For a closed layer, grant only the dependencies it owns, for example
`third_party: {api: {allow: [httpx]}}`. The layer's own default wins over the member
and workspace defaults.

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
| `meta/empty-project-rule-scope` | [Project rule files](project-rules.md#catch-stale-scopes) in `extensions` |
| `meta/empty-project-rule-target` | Project rule files in `extensions` |
| `meta/unknown-project-rule-package` | Project rule files in `extensions` |
| `meta/unused-project-rule-exclusion` | Project rule files in `extensions` |
| `modeling/prefer-domain-exception` | `style.errors`, or `errors` in a package override |
| `modeling/prefer-project-base-class` | `style.bases`, or `bases` in a package override |

Project settings take precedence over the base. Put `.smelt/base.yml` first
when composing several bases. An option like `{max: 3}` preserves a prior
`off`. Use `{state: on, max: 3}` to enable that rule explicitly.
Mappings such as
`style.imports` merge key by key. A plain list replaces the inherited list;
`{extend: [...]}` [adds to it](configuration.md#adding-to-an-inherited-list).

A plain `on` replaces a rule's inherited parameters. Check `smelt policy show`
for dropped values. Delete the local entry to keep the shared settings.
For example, `tests/unbounded-wait: on` loses `polling_loops: true`.

### Deviations

| Project convention | Entry |
| --- | --- |
| Absolute imports | `style: {imports: {style: absolute}}` |
| More forbidden module names | `style: {forbidden_names: {extend: [manager, managers]}}` |
| No postponed annotations | `style: {future_annotations: forbid}` |
| `isinstance` chains for type dispatch | `style: {type_dispatch: {style: allow}}` |
| Longer agent instructions | `rules: {docs/excess-instruction-words: {max: 350}}` |
| Branches with up to 15 statements | `rules: {complexity/excess-branch-statements: {max: 15}}` |
| Conditions with up to five terms | `rules: {complexity/excess-boolean-terms: {max: 5}}` |
| A mapping with externally determined keys | Use a JSON value type or [declare an open mapping](structure.md#open-mappings) once on the type alias |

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
base changes. For workspace members, review repeated rules and
`architecture.default_third_party`. Since 0.35 a member inherits that default
from the workspace root. The comparison skips project layout and rules inside
package overrides.

Where a local list repeats the inherited list and adds entries, consider the
suggested `{extend: [Api]}` form. Future base additions then reach the project.

### Conditions

The shared policy allows four terms in a condition. The default of
`complexity/excess-boolean-terms` is five. Each operand of `and` and `or`
counts once, and so does a call or a comparison.

```python
# One decision with four terms
if depth == 0 or path is None or path.name != "__init__.py" or module in seen:
    return False
```

For longer conditions, name the terms that answer one question or return
early for a separate case.
A name is computed before the condition. Where a term has a side effect or
relies on an earlier term, use an early return or a function instead. Do not
split into names that only repeat the expression.

For nested conditions that trigger Ruff `SIM102`, see
[how to keep evaluation order](ruff.md#keep-evaluation-order) while
staying within the four-term limit.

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

`idioms/forbidden-broad-suppress` reports `contextlib.suppress(Exception)`.
For broad `except` handlers, projects using Ruff can enable `BLE001` separately.

## Moving existing copies

Smelt keeps updating a managed `smelt.base.yml` at the root in place.
To switch to the new location, create `.smelt/` if needed and run
`git mv smelt.base.yml .smelt/base.yml`. Update `extends` in the file
that references the base, relative to that file. Keep any existing
`.smelt/debt.json` and Ruff files where they are. In a workspace, use one
copy at the root.

## Upgrade

Update the Smelt dependency and lockfile. Run `uv run smelt policy sync`,
review the diff, then run `uv run smelt policy check --active` and
`uv run smelt check`. Commit the updated base with the lockfile.
Keep local settings in the file that extends the base.

`sync` also updates Smelt's editor schema URLs in the root `smelt.yml` and
each workspace member. A local schema path or another host stays as it is.
A URL tracking `main` keeps tracking `main` at `docs/schema/smelt.schema.json`.

If the project checks in the Smelt skill, `smelt policy check` compares
`.agents/skills/smelt/VERSION` with the CLI.
Save local edits before running `smelt skill install --force`. The unmodified
installed `SKILL.md` is exempt from document word budgets. Local edits still count.

Projects that use the former `house-policy` package can follow the
[direct upgrade](upgrading.md#upgrade-directly-from-034-to-037) before
[separating Ruff](upgrading.md#run-ruff-separately).
