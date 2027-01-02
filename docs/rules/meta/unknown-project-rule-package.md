# meta/unknown-project-rule-package

An enabled project rule names a missing package or module.

- **Category:** meta
- **Activation:** policy — Enabled when extensions lists project rule files.
- **Automatic fix:** none; repair by hand
- **Guide:** Point project rules at existing production packages or modules

## Why

A rename can silently remove every target of a package limit. A full check looks up the exact dotted name in the production inventory, including namespace packages. A similarly prefixed sibling cannot satisfy it. A name with `*` must match at least one package or module.

## Bad

```python
classes.named("Helper").in_package("app.old_core")
```

## Good

```python
classes.named("Helper").in_package("app.core")
```

## How to fix

Update the package to its current dotted name or retire the obsolete rule.

## Config

- `extensions`
- `rules`
- `project.exclude`

Explain it in the terminal with `smelt explain meta/unknown-project-rule-package`.
