# architecture/uncovered-source

Strict coverage found source outside the package selection or the declared layers, or an exclusion without a reason.

- **Category:** architecture
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep new source in the selected packages and declared layers, or exclude it with a reason

## Why

A passing check is only useful when production code cannot silently escape its package selection or classification. Strict coverage inventories source roots and Python workspace members independently of project.root_packages. A module needs a role only where its architecture declares layers or features; each workspace member decides for itself. Pure package facades do not need their own layer.

## Bad

```yaml
# smelt.yml
project:
  root_packages: [backend]
rules:
  architecture/uncovered-source: on
# A new workspace library exists but is not selected or classified.
```

## Good

```yaml
# smelt.yml
project:
  root_packages: [backend, client]
  source_roots: [backend/src, libs/client/src]
rules:
  architecture/uncovered-source: on
architecture:
  layers:
    infrastructure: []
  layer_modules:
    infrastructure: [client]
```

## How to fix

Select missing production packages. Where layers or features are declared, move unclassified implementation into an existing layer. Deliberately excluded code needs project.exclude entries with path and reason. Coverage gaps cannot be hidden by inline ignores or a narrowed check.

## Config

- `project.root_packages`
- `project.source_roots`
- `project.exclude`
- `architecture.layer_modules.<layer>`

Explain it in the terminal with `smelt explain architecture/uncovered-source`.
