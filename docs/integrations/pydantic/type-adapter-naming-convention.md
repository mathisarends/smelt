# pydantic/type-adapter-naming-convention

A module-level Pydantic TypeAdapter has a name that omits its role.

- **Category:** pydantic
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** warning
- **Automatic fix:** none; repair by hand
- **Guide:** End module-level Pydantic TypeAdapter names with _ADAPTER or _adapter
- **Smell:** The name of a TypeAdapter looks like the data it validates.
- **No smell:** A published adapter name may need to stay stable for existing callers.
- **Fix:** Name the adapter explicitly and update its callers.

## Why

_HOLDINGS reads like a collection of holdings. The name _HOLDINGS_ADAPTER tells readers which object validates that collection. This opt-in rule accepts adapter or ADAPTER as the final underscore-separated word, including the name adapter itself. It checks direct assignments to a single name in the module body, including annotated assignments and TypeAdapter[T](...) calls. It recognizes imports from pydantic and pydantic.type_adapter, including aliases. It skips star imports, names bound more than once in the file, discard names, local variables, class attributes, factory results and tests.

## Bad

```python
from pydantic import TypeAdapter

_HOLDINGS = TypeAdapter(tuple[Holding, ...])
holdings = _HOLDINGS.validate_python(payload)
```

## Good

```python
from pydantic import TypeAdapter

_HOLDINGS_ADAPTER = TypeAdapter(tuple[Holding, ...])
holdings = _HOLDINGS_ADAPTER.validate_python(payload)
```

## How to fix

Append _ADAPTER to a constant or _adapter to a lowercase name. Choose a more specific name if that spelling is taken. Update references, imports and exports. Smelt leaves the rename to you because other projects may import the old name.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/type-adapter-naming-convention`.
