# meta/unused-suppression

An inline suppression or YAML ignore entry hides nothing, or a suppression names an unknown identifier.

- **Category:** meta
- **Activation:** default — Enabled by default.
- **Automatic fix:** some findings carry a fix
- **Guide:** Remove suppressions that no longer match a finding
- **Smell:** A suppression is stale or names an unknown rule.
- **No smell:** A suppression still matches. Selecting this rule alone checks inline comments only. Run smelt check --show-coverage for YAML ignore entries.

## Why

Stale suppressions hide future violations on the same line and make readers believe there is an exception where there is none. Inline exceptions require one full rule name and a reason. File exceptions belong in a reasoned YAML ignore entry. After a complete check, an ignore entry that hid no finding is reported too, such as one whose paths match no file. In an entry that is in use, each path and module that hid no finding is reported on its own. Selecting meta/unused-suppression alone checks inline comments against the project's enabled rules. Selecting other rules with it limits that audit to those rules. Use a full check for YAML ignore entries. Limited runs do not judge entries, and neither do runs that skip the entry's rule or a rule it depends on. For example, meta/uncovered-package-facade only has findings when api/prefer-facade-import runs. In a uv workspace with an omitted member, entries that can match its files and entries for rules that read other modules are not judged. `--show-coverage` names them and the member. A package under `project.exclude` with a reason does not count as omitted.

## Bad

```python
import os  # smelt: ignore[architecture/forbidden-layer-dependency] -- legacy
```

## Good

```python
import os
```

## How to fix

Remove an unused comment or ignore entry, or the single path or module the finding names. When the finding names the line it missed, move the directive there, or put `# smelt: ignore[<rule>] -- <reason>` on its own line directly above the statement. `smelt check --fix` rewrites the retired `ignore-next`. Check the intended scope before renaming a retired selector. An invalid directive never hides a finding.

## Config

- `rules`
- `ignore`

Explain it in the terminal with `smelt explain meta/unused-suppression`.
