# layout/module-name-convention

A module or package violates a declared naming convention.

- **Category:** layout
- **Activation:** explicit — Enable with rules: {layout/module-name-convention: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Follow the module and package naming policy

## Why

Generic names such as utils hide responsibility. A separate private_modules policy can also forbid leading underscores on modules and packages. Each restriction applies only where declared. A package named directly in architecture.shared or in architecture.layer_modules is exempt from forbidden_names. Its contents still follow the policy and the layer keeps its dependency restrictions. Python entry points keep their reserved names. Private functions and attributes are unaffected.

## Bad

```text
app/utils.py
app/_service.py
```

## Good

```text
app/durations.py
app/service.py
```

## How to fix

Choose a descriptive permitted module name and update imports and exports. No files are renamed automatically.

## Config

- `architecture.shared`
- `architecture.layers`
- `rules.layout/module-name-convention.forbidden_names`
- `rules.layout/module-name-convention.private_modules`
- `overrides`

Explain it in the terminal with `smelt explain layout/module-name-convention`.
