# complexity/excess-module-imports

A module imports too many project modules outside its own package.

- **Category:** complexity
- **Activation:** policy — Enabled when style or a package override sets module_import_exemptions. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep project imports outside the current package within the limit; split modules by responsibility

## Why

Many independent project dependencies can signal that a module coordinates too many responsibilities. The rule counts the distinct project modules that a module imports directly. Direct siblings, the module's own package facade, the standard library and third-party packages do not count, but subpackages do. Initializers and declared composition roots are exempt by default. The check cannot spot a module that does too much with siblings alone.

## Bad

```python
# app/client.py
from app.users.read import Read
from app.users.write import Write
from app.billing.pay import Pay
```

## Good

```python
# app/client.py, after deliberate facade review
from app.users import Read, Write
from app.billing import Pay
```

## How to fix

Split a cohesive responsibility into its own module or depend on deliberate package facades. Set max on the rule entry to change the limit of 20. module_import_exemptions names the exempt kinds of modules: facades and composition_root by default, and wiring if you add it.

## Config

- `style.module_import_exemptions`
- `overrides`
- `rules`
- `architecture.composition_root`
- `architecture.import_graph.type_checking`

Explain it in the terminal with `smelt explain complexity/excess-module-imports`.
