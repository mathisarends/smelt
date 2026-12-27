# meta/unused-project-rule-exclusion

An exclusion removes no eligible source from an enabled project rule.

- **Category:** meta
- **Activation:** policy — Enabled when extensions lists project rule files.
- **Automatic fix:** none; repair by hand
- **Guide:** Exclude only subtrees that the project rule would otherwise check

## Why

An old exception can hide future code. A full check verifies each excluding_package argument within the rule's member, layer and package. An exclusion covered by a broader exclusion is redundant. A source counts even if it contains no violation.

## Bad

```python
classes.named("Helper").in_package("app.core").excluding_package("app.ui")
```

## Good

```python
classes.named("Helper").in_package("app.core")
```

## How to fix

Remove the redundant exclusion or point it at the intended subtree.

## Config

- `extensions`
- `rules`
- `project.exclude`

Explain it in the terminal with `smelt explain meta/unused-project-rule-exclusion`.
