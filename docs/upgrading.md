# Upgrading Smelt

## Move mirror exclusions to ignore entries

`smelt config migrate --write` replaces `tests.mirror_exclude`.

```yaml
ignore:
  - rule: tests/misplaced-test
    paths: [tests/e2e/**]
    reason: A browser run spans the whole application.
```

Review migrated comments and replace `Moved from tests.mirror_exclude` with
a reason. Recheck copied entries when the base changes.

## Upgrade from 0.40 to 0.41

1. Start with a clean checkout. For YAML versions 1 to 4, preview
   `uvx --from smelt-cli==0.40.0 smelt config migrate` and apply with `--write`.
   Version 0.41 requires YAML 5.
2. With 0.40, review `smelt debt --show --format json` and `smelt check --no-debt`.
   Remove `debt` from bases, projects and members. Full checks now report
   every finding.
3. Pin `smelt-cli==0.41.0` in your project, [hooks and CI](integrations.md).
   Update the lockfile. [Load library packs](#move-library-checks-to-project-rules)
   before syncing Smelt Policy.
4. Preview `smelt config migrate`, resolve any manual decisions and apply
   with `--write`. Check the resulting [layers and libraries](configuration.md).
   Review the modules whose layer changes. Packages named after layers
   can pick up new restrictions.
5. Run `smelt check --strict-coverage`. Refresh installed skills with
   `smelt skill install --force`.

## Move library checks to project rules

To keep all five checks removed from Smelt Policy, merge these entries into
the root configuration. Preserve existing extensions and overrides.

```yaml
extensions:
  - package:smelt-cli/fastapi
  - package:smelt-cli/fastapi-canon
  - package:smelt-cli/dishka
rules:
  dishka/redundant-provider: on
  fastapi-canon/contract-in-router: on
  fastapi-canon/prefer-empty-response: on
  fastapi/missing-route-contract: on
  fastapi/redundant-router-name: on
```

Run `smelt extensions sync`, then `smelt policy sync` if you use the
managed base. Run `smelt extensions check` and a full `smelt check`.
Commit the snapshots with the policy. Load the relevant packs even if you
only use their handler or injection exemptions.

## Restrict callers of a local package

Remove the old `importers` entry if layers already limit the callers.
Otherwise give the package its own layer or add a [project rule](project-rules.md).
For `app.library: {only: [app.client]}`, use

```python
from smelt.rules import forbid, imports

forbid(
    "project/library-callers",
    imports.to_package("app.library").excluding_package("app.library", "app.client"),
    hint="Import app.library only from app.client.",
)
```

## Migration reference

See the [command replacements and detailed migration examples](https://github.com/mathisarends/smelt/blob/5862462ed17a3f034fc2467f40c715e523d25c3b/docs/upgrading.md)
for this release and earlier versions.
