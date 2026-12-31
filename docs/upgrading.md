# Upgrading Smelt

## Upgrade from 0.41 to 0.42

In a clean checkout, pin `smelt-cli==0.42.0` and update the lockfile,
[hooks and CI](integrations.md). Migration renames `docs.budgets` to
`docs.prose_budgets`. If a file sets both, combine them first.
Review limits that counted fenced code.

Migration removes `package:smelt-cli/fastapi` and `package:smelt-cli/fastapi-canon`,
their rules and exceptions. Delete unused snapshots from `.smelt/extensions/`
afterwards. Review new findings on handlers and injected parameters.

Skip `smelt policy` commands unless you use [Smelt Policy](policy.md).

```console
smelt policy sync
smelt config migrate
```

Review the diff, then remove the retired `docs/excess-paragraph-words`
rule and convert `ignore-next` comments.

```console
smelt config migrate --write
smelt check --select meta/unused-suppression --fix
```

## Move mirror exclusions to ignore entries

The migration replaces `tests.mirror_exclude` with a reasoned exception.

```yaml
ignore:
  - rule: tests/misplaced-test
    paths: [tests/e2e/**]
    reason: A browser run spans the whole application.
```

Review migrated comments. Replace `Moved from tests.mirror_exclude`
placeholders with reasons. A local list replaces inherited entries, so review
copied entries when the base changes.

## Check the result

Back up local skill edits before refreshing an installed skill with
`smelt skill install --force`. Run `smelt policy check --active`. Delete
settings it marks redundant, including a repeated `layout/misplaced-local-helper: on`.
Rerun the command.

Run `smelt check --strict-coverage`. Review unused exceptions, exclusions
already covered by Git and suggestions to move exceptions into Python.
Smelt Policy now checks local helpers and permits READMEs at the project
root and uv member roots. List other required files explicitly. At any depth
the prose limits are 400 words for READMEs and 150 for `AGENTS.md` and
`CLAUDE.md`. A higher root-only budget cannot override a matching glob.

```yaml
docs:
  allow: {extend: [docs/install.md]}
```

## Upgrade from 0.40 to 0.41

Follow the [0.41 instructions](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#upgrade-from-040-to-041)
first. Review the modules whose layer changes, especially at the features root.

## Move library checks to project rules

[Load the library packs](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#move-library-checks-to-project-rules)
before syncing the 0.41 policy.

## Restrict callers of a local package

If layers already limit the callers, remove the old `importers` entry.
Otherwise give the package its own layer or add a [project rule](project-rules.md).

```python
from smelt.rules import forbid, imports

forbid(
    "project/library-callers",
    imports.to_package("app.library").excluding_package("app.library", "app.client"),
    hint="Import app.library only from app.client.",
)
```
