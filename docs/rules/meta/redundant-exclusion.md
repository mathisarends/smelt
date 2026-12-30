# meta/redundant-exclusion

A project exclusion repeats a path already ignored by Git.

- **Category:** meta
- **Activation:** default — Enabled by default.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep project.exclude for paths that Git leaves in the inventory

## Why

Smelt skips untracked files ignored by repository .gitignore files. Repeating the path in project.exclude can keep hiding code after the Git rule changes. A full check reports literal paths and directory trees such as build/** when Git ignores the path or an ancestor and the index contains no matching files. Other globs, local Git excludes, non-Git projects and scoped checks are outside this check.

## Bad

```yaml
project:
  exclude:
    build/**: Generated files already ignored by build/ in .gitignore.
```

## Good

```yaml
project:
  exclude:
    tests/fixtures/**: Versioned examples of violations.
```

## How to fix

Remove the redundant entry from project.exclude and keep the .gitignore rule.

## Config

- `project.exclude`

Explain it in the terminal with `smelt explain meta/redundant-exclusion`.
