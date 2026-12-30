# Upgrading Smelt

The path from the last release to this version. The [changelog](../CHANGELOG.md)
explains each change.

## Upgrade from 0.41

1. Change the pinned version in the project, lockfile, hooks and CI together.
2. Rename the budgets. Lower a number that left room for code examples, which no
   longer count:

   ```yaml
   docs:
     prose_budgets: {README.md: 400}   # was: budgets
   ```

3. Update the shared policy, the config and retired comments:

   ```bash
   smelt policy sync            # only with Smelt Policy
   smelt config migrate --write
   smelt check --select meta/unused-suppression --fix
   ```

4. Smelt Policy now rejects unlisted Markdown files. Delete working notes and list the
   pages you keep:

   ```yaml
   docs:
     allow: {extend: [docs/*.md]}
   ```

5. Run `smelt check`.

## Upgrade from 0.40 or older

Follow the [guide of 0.41][old] first. It keeps the steps for every earlier release.

## Upgrade to YAML version 5

```bash
uvx --from smelt-cli==0.40.0 smelt config migrate           # preview
uvx --from smelt-cli==0.40.0 smelt config migrate --write
```

Later versions read only `version: 5`, so convert versions 1 through 4 with 0.40.0.
The [guide of 0.41][yaml] covers the settings that need a decision.

[old]: https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md
[yaml]: https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#upgrade-to-yaml-version-5
