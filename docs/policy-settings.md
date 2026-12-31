# Project settings with the House Style

Here is a project after [adopting the style](policy.md) and running
`smelt architecture init`. You can omit either file from `extends`.

## Project and style overrides

Use `smelt.yml` for the project layout and deliberate changes to shared rules.

```yaml
version: 6
extends:
  - .smelt/style.yml
  - .smelt/architecture.yml

project:
  source_roots: [src]
  root_packages: [app]
  test_roots: [tests]

tests:
  layout: mirror

rules:
  layout/import-style-convention: {style: absolute}
  layout/module-name-convention: {forbidden_names: {extend: [manager, managers]}}
  modeling/prefer-domain-exception: {base: app.errors.AppError}
  idioms/prefer-match-type-dispatch: off
  complexity/excess-boolean-terms: {max: 5}
  typing/prefer-type-statement: on
```

`on` enables a rule, `off` disables it and a mapping of parameters enables
the rule with those values. For supported lists, `extend` appends to the
inherited list. A plain list replaces it.

## Import permissions and package APIs

Edit `.smelt/architecture.yml` to describe which modules may depend on one
another. Here only the adapter layer may import HTTPX.

```yaml
version: 6
architecture:
  layer_root: app
  layers:
    domain: []
    adapters: [domain]
  third_party:
    adapters: [httpx]
  packages:
    orders:
      match: app.domain.orders
      min_imports_to_bundle: 3
      min_importers_to_export: 2

rules:
  architecture/import-cycle: on
  api/deep-reexport: on
  api/excess-package-import-paths: on
  api/missing-facade-export: on
```

## Inspect resolved settings

```console
smelt style show
smelt architecture show
smelt config show --sources
```

The combined view also shows which file supplied each setting.

## Module docstrings that a program prints

Add an exception in `smelt.yml` for the file that needs it.

```yaml
ignore:
  - rule: layout/module-docstring-convention
    paths: [src/app/cli.py]
    reason: argparse prints the module docstring as help.
```
