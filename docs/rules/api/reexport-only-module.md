# api/reexport-only-module

An ordinary module consists entirely of explicit re-exports.

- **Category:** api
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep forwarding modules in explicitly named public entry points

## Why

A module that only forwards names adds another import path to maintain. This opt-in rule looks for direct imports marked by same-name aliases or a single literal __all__ list or tuple covering every import binding. A module docstring and future imports are allowed. The check is limited to ordinary production modules with distinct, unambiguous bindings. Package initializers, star imports, rebinding, conditional imports and dynamic export declarations fall outside this source pattern. A module named literally in a package's public list may forward names. A wildcard alone does not grant this exception.

## Bad

```python
# app/events_api.py
from .events import Event as Event

# app/client.py
from .events_api import Event
```

## Good

```python
# app/client.py
from .events import Event
```

## How to fix

Review moving callers to the defining module or an intentional package API. List a supported compatibility module in the package's public entry points. Check published import paths, side effects and cycles before removing a forwarding module. This is a read-only review.

## Config

- `architecture.packages`
- `rules`
- `overrides`

Explain it in the terminal with `smelt explain api/reexport-only-module`.
