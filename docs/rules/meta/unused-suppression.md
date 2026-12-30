# meta/unused-suppression

An inline suppression or YAML ignore entry hides nothing, or a suppression names an unknown identifier.

- **Category:** meta
- **Activation:** default — Enabled by default.
- **Automatic fix:** some findings carry a fix
- **Guide:** Remove suppressions that no longer match a finding
- **Smell:** A suppression is stale or names an unknown rule.
- **No smell:** A suppression still matches. Selecting this rule alone checks inline comments only. Run smelt check --show-coverage for YAML ignore entries.

## Why

Stale suppressions hide future violations on the same line and make readers believe there is an exception where there is none. The rule reports an inline comment that hides no finding or names an unknown rule. After a complete check it also reports an ignore entry, or a single path or module in one, that hid no finding. Limited runs do not judge ignore entries, and neither do runs that skip a rule the entry depends on.

## Bad

```python
import os  # smelt: ignore[architecture/forbidden-layer-dependency] -- legacy
```

## Good

```python
import os
```

## How to fix

Remove an unused comment or ignore entry, or the single path or module the finding names. When the finding names the line it missed, move the directive there, or put it on its own line directly above the statement. `smelt check --fix` rewrites the retired `ignore-next`. An invalid directive never hides a finding.

## Config

- `rules`
- `ignore`

Explain it in the terminal with `smelt explain meta/unused-suppression`.
