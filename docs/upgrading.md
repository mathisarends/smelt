# Upgrading Smelt

## Unreleased

Version 5 files still load. To switch to version 6, preview `smelt config migrate`
from the project root, then add `--write`. Review changed bases and workspace
members together.

Migration preserves your old base. To adopt the [House Style](policy.md),
run `smelt style sync`. Before changing `extends`, keep any import boundaries,
overrides, `docs` settings and `docs/excess-instruction-words` limit you need.
`smelt architecture init` extracts inline boundaries from `smelt.yml` and
leaves inherited files alone.

Move each `style` setting under its rule. For example, `style: {comments: forbid}`
becomes `rules: {layout/forbidden-comment: on}`. Parameters enable their rule.
Migration keeps a disabled rule off when it has custom parameters.

Migration removes `complexity/duplicate-parameter-group` and
`complexity/repeated-numeric-factor`. `complexity/duplicate-function` remains available.

Version 6 makes `meta/uncovered-package-facade` opt-in. Migration preserves
it for existing facade import checks. The shared style permits three filename
parts and enables
`layout/forbidden-nested-class`. Projects can still opt into
`modeling/duplicate-str-enum`, `complexity/inline-constructor-receiver`
and `complexity/excess-private-definitions`. The tuple check starts at three
items, even when two types match.

### Project rules

Import [project rules](project-rules.md) from `smelt.architecture` or
`smelt.style`. `smelt.rules` still loads until the next release.

| `smelt.rules` | Now |
| --- | --- |
| `"project/name"` | `"name"`, still `project/name` in `smelt.yml` |
| `excluding_package` | `not_in_package`, for imports `not_from_package` |
| `imports.in_package`, `in_layer` | `from_package`, `from_layer` |
| `in_member` | the rule in the member's `smelt.yml` |
| `packages....files("router.py")` | `architecture.packages` with `required: [router]` |

## Upgrade from 0.41 to 0.42

Follow the [0.42 guide](https://github.com/mathisarends/smelt/blob/v0.42.0/docs/upgrading.md#upgrade-from-041-to-042)
for [hooks and CI](integrations.md), FastAPI pack removal and layout changes.

```console
smelt config migrate
smelt config migrate --write
smelt check --select meta/unused-suppression --fix
smelt check --strict-coverage
```

Replace `Moved from tests.mirror_exclude`
placeholders with reasons. Local lists replace inherited entries.

## Upgrade from 0.40 to 0.41

Follow the [0.41 instructions](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#upgrade-from-040-to-041)
first. Review the modules whose layer changes.

## Move library checks to project rules

[Load the library packs](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#move-library-checks-to-project-rules)
before syncing the 0.41 policy.

## Restrict callers of a local package

If layers already limit the callers, remove the old `importers` entry.
Otherwise give the package its own layer or add a [project rule](project-rules.md).

```python
from smelt.architecture import forbid, imports

forbid(
    "library-callers",
    imports.to_package("app.library").not_from_package("app.library", "app.client"),
    hint="Import app.library only from app.client.",
)
```
