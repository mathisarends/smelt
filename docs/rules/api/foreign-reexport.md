# api/foreign-reexport

A package initializer re-exports a name defined outside its package.

- **Category:** api
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Re-export only names defined inside the package
- **Smell:** A package initializer re-exports a name whose defining module lies outside that package.
- **No smell:** Unexported imports, composition roots, wiring modules, guarded or rebound imports and third-party sources are not reported.
- **Fix:** Import the names from their owning package where they are used, or export them from a package that contains the defining module.

## Why

A package initializer is the public API of the code below it. Re-exporting a sibling's or parent's name gives it a second import path that the owning package does not control, so a move in the owner breaks callers through a module they never chose. The rule reports a from-import in a production __init__.py when the source is a project module outside the package and a static __all__ or a same-name alias exports the name. Composition roots and declared wiring modules are skipped because they assemble names they do not own. Star imports and dynamic export lists are not seen.

## Bad

```python
# app/assembly/__init__.py
from ..rtc.router import router as rtc_router
from ..tools import agent_server

__all__ = ["agent_server", "rtc_router"]

# app/server.py
from .assembly import agent_server, rtc_router
```

## Good

```python
# app/server.py
from .rtc.router import router as rtc_router
from .tools import agent_server
```

## How to fix

Import the names from their owning package where they are used, or export them from a package that contains the defining module. When the module assembles the application, declare it as the composition root or a wiring module instead.

## Config

- `rules`
- `architecture.composition_root`
- `architecture.wiring`

Explain it in the terminal with `smelt explain api/foreign-reexport`.
