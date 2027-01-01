# Upgrading Smelt

## Unreleased

Version 5 files still load, but a base synced by 0.42 names two retired rules.
Migrate right after the upgrade, from the project root:

```console
smelt config migrate
smelt config migrate --write
smelt extensions sync
smelt skill install --force
smelt check --strict-coverage
```

Skip `extensions sync` without rule packs and `skill install` without a local
skill. Review changed bases and workspace members together.

Migration keeps your old base, so remove `smelt policy check --active` from
hooks and CI. To adopt the [House Style](policy.md) instead, run
`smelt style sync` and check it with `smelt style sync --check --active`. Before
changing `extends`, keep any import boundaries, overrides, `docs` settings and
`docs/excess-instruction-words` limit you need.

Options now sit under their rule. For example, `style: {comments: forbid}`
becomes `rules: {layout/forbidden-comment: on}`. Options enable their rule, and
`on` alone uses the defaults. Migration writes `off` for rules that were disabled
or still waited for a `style` setting.

Migration keeps `meta/uncovered-package-facade`, now opt-in, for existing facade
checks. The House Style permits three filename parts and enables
`layout/forbidden-nested-class`.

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
