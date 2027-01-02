# Upgrading Smelt

## Unreleased

Smelt drops the Dishka pack. Run `smelt config migrate --write`, then delete
`.smelt/extensions/dishka.json`.

The House Style adds `complexity/inline-constructor-receiver` and
`modeling/duplicate-str-enum`. Run `smelt style sync` and delete your own lines.

`smelt style sync --check --active` now also fails on an outdated skill or schema
line and on redundant settings.

## Upgrade from 0.42 to 0.43

Pin `smelt-cli==0.43.0` in the project, [hooks and CI](integrations.md).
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
changing `extends`, keep the import boundaries, overrides, `docs` settings and
[omitted rules](#rules-the-house-style-leaves-out) you need.

Options now sit under their rule. For example, `style: {comments: forbid}`
becomes `rules: {layout/forbidden-comment: on}`. Options enable their rule, and
`on` alone uses the defaults. Migration writes `off` for rules that were disabled
or still waited for a `style` setting.

The House Style permits three filename parts and enables
`layout/forbidden-nested-class`.

### Rules the House Style leaves out

Copy what you need from the 0.42 base.

```yaml
# Import boundaries and package APIs. A package that sets
# min_imports_to_bundle or min_importers_to_export enables that check itself.
architecture:
  # Smelt 0.43 also needs the rule architecture/import-cycle: on.
  import_graph: {cycles: [modules]}

rules:
  api/foreign-reexport: on
  api/reexport-only-module: on
  architecture/unclassified-module: on
  architecture/uncovered-source: on
  complexity/excess-module-imports:
    max: 10
    exemptions: [facades, composition_root, wiring]
  meta/unused-allowance: on
  visibility/foreign-private-access: on

  # Style
  complexity/excess-private-definitions: {max: 12}
  docs/excess-instruction-words: {max: 250}
```

### Project rules

Import [project rules](project-rules.md) from `smelt.architecture` or
`smelt.style`. `smelt.rules` still loads until 0.44.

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

## Upgrade from 0.40 to 0.41

Follow the [0.41 instructions](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#upgrade-from-040-to-041)
first.
