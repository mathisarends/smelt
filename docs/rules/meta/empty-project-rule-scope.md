# meta/empty-project-rule-scope

An enabled project rule reaches no production source.

- **Category:** meta
- **Activation:** policy — Enabled when extensions lists project rule files.
- **Automatic fix:** none; repair by hand
- **Guide:** Give each enabled project rule at least one production source to check

## Why

Valid member, layer and package names can still have an empty intersection. A full check considers rule settings and exclusions. A package files requirement needs a package initializer. For code checks scoped to a workspace member, empty files, docstrings, pass and ellipses alone cannot stand in for the moved code. No violation is required.

## Bad

```python
classes.named("Helper").in_package("app.core").excluding_package("app.core")
```

## Good

```python
classes.named("Helper").in_package("app.core")
```

## How to fix

Review the combined scopes, exclusions and local rule settings or retire the rule.

## Config

- `extensions`
- `rules`
- `project.exclude`

Explain it in the terminal with `smelt explain meta/empty-project-rule-scope`.
