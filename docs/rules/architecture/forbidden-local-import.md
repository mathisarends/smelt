# architecture/forbidden-local-import

A local import does not defer a declared optional dependency.

- **Category:** architecture
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep imports at module scope unless a function defers an optional dependency

## Why

Module-level imports make dependencies visible. A function can defer an extra named in architecture.optional_imports or a project module that loads that extra through unconditional imports. The graph follows the same explicit startup edges as architecture/eager-optional-import. A named import can trigger a literal __getattr__ branch that imports and returns that export. Other deferred imports, fallbacks and typing guards do not explain a local import. Smelt checks each import statement in function and class bodies, including discovered tests. A class body at module scope runs immediately. Top-level conditionals and dynamic loader calls fall outside this rule. With no extras the scope matches Ruff PLC0415 on the Python files Smelt checks. Smelt Policy enables this rule. If you also use Ruff, let one tool own local imports on those files. Smelt does not read Ruff's exemptions.

## Bad

```python
def count():
    import os

    return os.cpu_count()
```

## Good

```python
import os


def count():
    return os.cpu_count()
```

## How to fix

Move ordinary imports to module scope. Declare real extras once in architecture.optional_imports. For another necessary delay such as measured CLI startup cost, explain it at the import with a reasoned Smelt suppression. Moving imports can change initialization order.

## Config

- `rules`
- `architecture.optional_imports`
- `project.test_roots`

Explain it in the terminal with `smelt explain architecture/forbidden-local-import`.
