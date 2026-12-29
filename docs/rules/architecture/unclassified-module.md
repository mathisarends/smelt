# architecture/unclassified-module

A module maps to no feature, layer, shared set or composition root.

- **Category:** architecture
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Place every module in a feature, a layer, the shared set or the composition root

## Why

Unclassified modules are exempt from layer and feature boundary checks: a domain module may import them. Composition-root/wiring restrictions and configured cycle checks still apply. Central code such as a database or storage package can be assigned through layer_modules. Root packages with no classified module at all (libraries) are skipped.

## Bad

```python
gateway/
  platform/db.py    # neither shared, a layer nor a feature
```

## Good

```python
# smelt.yml
architecture:
  layers: {infrastructure: []}
  layer_modules: {infrastructure: [gateway.platform]}
```

## How to fix

Assign the package under layer_modules, list it in architecture.shared or composition_root, or move it into a feature.

## Config

- `architecture.layer_modules.<layer>`
- `architecture.shared`
- `architecture.composition_root`

Explain it in the terminal with `smelt explain architecture/unclassified-module`.
