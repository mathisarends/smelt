# meta/prefer-inline-suppression

A YAML ignore entry covers only a few places that a comment can cover.

- **Category:** meta
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Write an exception for up to three places as a smelt comment beside the code; keep YAML ignore entries for whole files and groups of files
- **Smell:** An ignore entry names a file to excuse one line of it.
- **No smell:** The entry covers a directory, a file name, a limit for the whole module or more than three places. Exclude generated files in project.exclude, because their generator drops the comment.

## Why

An ignore entry for a file also hides every later finding of its rule there, and a reader of the code never sees the exception. A comment covers one statement and stands beside it. This opt-in rule reports an entry for one rule whose paths and modules all name single Python files and whose hidden findings lie at one to three places in total. Entries with a wildcard or a directory describe a group of files and stay in YAML. So do entries for a rule family, for findings without a line, such as file names and document budgets, for layout/forbidden-comment, which accepts no comment as an exception, and for rules that judge a whole module and report it at its first import or definition: api/excess-package-import-paths, api/reexport-only-module, complexity/excess-module-imports, complexity/excess-private-definitions and layout/module-docstring-convention. Only a check of the whole project judges entries.

## Bad

```yaml
ignore:
  - rule: layout/forbidden-docstring
    paths: [tests/test_tools.py]
    reason: Proves that no docstring reaches the model.
```

## Good

```yaml
# tests/test_tools.py
# smelt: ignore-next[layout/forbidden-docstring] -- Proves that no docstring reaches the model.
"""Developer documentation."""
```

## How to fix

Write `# smelt: ignore-next[<rule>] -- <reason>` on its own line directly above each statement the finding lists, then remove the entry. Check first whether the code can follow the rule instead. No file is rewritten.

## Config

- `rules`
- `ignore`

Explain it in the terminal with `smelt explain meta/prefer-inline-suppression`.
