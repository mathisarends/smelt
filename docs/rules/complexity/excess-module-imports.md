# complexity/excess-module-imports

A module imports too many project modules outside its own package.

- **Category:** complexity
- **Activation:** policy — Enabled when style or a package override sets module_import_exemptions. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep project imports outside the current package within the limit; split modules by responsibility

## Why

Many independent project dependencies can signal that a module coordinates too many responsibilities. Unlike api/excess-package-import-paths, this review counts distinct direct target modules across every project root package, without requiring a contract on each target package. Direct siblings and the caller's own package facade do not count. A subpackage has its own boundary, so imports of it or its modules still count. This check cannot spot a module doing too much with siblings alone. Repeated imports and multiple symbols from one module count once. Facade re-exports count at the facade path used by the caller, not at their defining modules. Standard-library and third-party imports never count; TYPE_CHECKING imports follow the existing architecture.import_graph.type_checking policy. Initializers and declared composition roots are exempt by default. Review the responsibilities of the caller before combining dependencies.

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

Split a cohesive responsibility into its own module or depend on deliberate package facades. Review import cycles and initializer side effects before adding re-exports. No automatic rewrite is performed. Enable it with rules: {complexity/excess-module-imports: {state: on, max: 15}}; max defaults to 20, zero is supported, and an entry in a style override's rules refines it for that package. module_import_exemptions defaults to [facades, composition_root]. Projects can limit imports even in wiring modules. Add wiring to the list to exempt modules declared under architecture.wiring, as the shared policy does. An empty list checks all modules.

## Config

- `style.module_import_exemptions`
- `overrides`
- `rules`
- `architecture.composition_root`
- `architecture.import_graph.type_checking`

Explain it in the terminal with `smelt explain complexity/excess-module-imports`.
