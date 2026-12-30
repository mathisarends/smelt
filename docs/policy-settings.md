# Project settings on top of Smelt Policy

Add what only the project knows, and change the shared conventions it does not
follow. [Smelt Policy](policy.md) explains how to adopt the base.

## Describe the project

```yaml
version: 5
extends: [.smelt/base.yml]

project:
  source_roots: [.]
  root_packages: [app]
  test_roots: [tests]

architecture:
  third_party: {everywhere: [pydantic]}
  packages:
    orders:
      match: app.orders
      min_imports_to_bundle: 3
      min_importers_to_export: 2

tests:
  layout: mirror

style:
  errors: {base: app.errors.AppError}
```

The base allows no third-party imports in a layer until `third_party` lists them.

## Find rules that wait for a setting

```console
smelt config show
```

```text
# modeling/prefer-domain-exception (enabled in .smelt/base.yml) is dormant until style or a package override sets errors, including {}
```

A dormant rule reports nothing until the project declares the setting.

## Deviations

```yaml
style:
  imports: {style: absolute}
  forbidden_names: {extend: [manager, managers]}
  future_annotations: forbid
  type_dispatch: {style: allow}
rules:
  complexity/excess-boolean-terms: {max: 5}
  complexity/excess-branch-statements: {max: 15}
  docs/excess-instruction-words: {max: 350}
```

`extend` adds to a list of the base. A plain list replaces it.

## Package APIs and type aliases

```yaml
rules:
  api/deep-reexport: on
  api/misplaced-dunder-all: on
  meta/uncovered-package-facade: {state: on, max: 3}
  typing/prefer-type-statement: on
```

The base leaves these four conventions to the project. It sets
`meta/uncovered-package-facade` to `off`, so `max` alone does not enable that rule.

## Redundant settings

```console
smelt policy show
```

```text
  rules.complexity/excess-positional-parameters.max = 3  (redundant)
  rules.tests/unbounded-wait = "on"  (drops polling_loops: true)
Redundant settings: 1. Each repeats a base or a default. Without them, the resolved policy stays the same.
```

Delete redundant entries, because `smelt policy check` fails on them. A plain `on`
drops the options that the base sets for the rule, so delete that entry too unless
you want this.

## Conditions

```python
if depth == 0 or path is None or path.name != "__init__.py" or module in seen:
    return False
```

This condition has four terms, the shared limit. For more, name the terms that
belong together or return early.

## Module docstrings that a program prints

```yaml
ignore:
  - rule: layout/module-docstring-convention
    paths: [app/cli.py]
    reason: argparse prints the module docstring as help.
```

The base forbids module docstrings. Docstrings of protocols and abstract classes
stay allowed.
