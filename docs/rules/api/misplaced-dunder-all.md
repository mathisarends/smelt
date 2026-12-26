# api/misplaced-dunder-all

An ordinary module declares __all__ outside a package initializer.

- **Category:** api
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Declare __all__ only in package initializers or explicitly named public modules

## Why

This opt-in convention puts deliberate export lists in __init__.py so a package has one visible public facade. It reports module-scope __all__ bindings, including guarded, annotated, augmented and imported bindings. Function/class-local names and test files are outside scope. Package initializers and modules named literally in a package's public list may declare __all__. A wildcard alone does not grant this exception. layout/definition-order independently checks definition order.

## Bad

```python

# app/events.py
def open_events(): ...
__all__ = ["open_events"]
```

## Good

```python

# app/events.py
def open_events(): ...

# app/__init__.py
from .events import open_events
__all__ = ["open_events"]
```

## How to fix

Review the package API and move the deliberate export list to __init__.py, preserving intended re-exports and checking cycles. Removing __all__ can change star imports and the visibility evidence used by other rules. No list is moved or removed automatically. Enable rules: {api/misplaced-dunder-all: on}; closest package overrides can retain compatibility modules.

## Config

- `architecture.packages`
- `rules`
- `overrides`

Explain it in the terminal with `smelt explain api/misplaced-dunder-all`.
