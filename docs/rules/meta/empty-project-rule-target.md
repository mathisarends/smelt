# meta/empty-project-rule-target

A project requirement matches no class in its scope.

- **Category:** meta
- **Activation:** policy — Enabled when extensions lists project rule files.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep each class requirement attached to at least one class in its scope

## Why

After a rename, a method requirement can stop checking any class. A full check looks for at least one class matching the selected names or suffixes after scopes, exclusions and local settings apply. A class counts even when it already provides the required method. Forbidden names and words may be absent.

## Bad

```python
classes.named("OldHandler").method("handle").is_async()
```

## Good

```python
classes.named("AgentHandler").method("handle").is_async()
```

## How to fix

Update the class selector or its scope, or retire the obsolete requirement.

## Config

- `extensions`
- `rules`
- `project.exclude`

Explain it in the terminal with `smelt explain meta/empty-project-rule-target`.
