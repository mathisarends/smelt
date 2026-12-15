# meta/unused-suppression

An inline suppression is unused or names an unknown identifier.

- **Category:** meta
- **Activation:** default — Enabled by default.
- **Severity when active:** warning
- **Automatic fix:** some findings carry a fix
- **Guide:** Remove suppressions that no longer match a finding

## Why

Stale suppressions hide future violations on the same line and make readers believe there is an exception where there is none. Inline exceptions require one full rule name and a reason. File exceptions belong in a reasoned YAML ignore entry.

## Bad

```python
import os  # smelt: ignore[architecture/forbidden-layer-dependency] -- legacy
```

## Good

```python
import os
```

## How to fix

Remove an unused comment. When the finding names the line it missed, move the directive there, or put `# smelt: ignore-next[<rule>] -- <reason>` on its own line directly above the statement. Check the intended scope before renaming a retired selector. An invalid directive never hides a finding.

## Config

- `rules`
- `ignore`

Explain it in the terminal with `smelt explain meta/unused-suppression`.
