# typing/redundant-optional-collection

A parameter accepts None only to replace it with an empty collection.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Use an empty collection default only when the signature and callers permit it
- **Smell:** None and an empty collection mean the same, and the function converts one into the other.
- **No smell:** None means not supplied or unknown, or a framework, base class or Protocol defines the signature.
- **Fix:** Check callers and fields that forward None before switching to an empty default.

## Why

None and an empty collection then mean the same. Callers have to wonder whether they differ, and the function needs an extra step before it can use the value. An immutable empty default says it in the signature. The rule reports a parameter with the default None whose annotation holds only collections and None, when every use replaces None with an empty collection: columns or [], columns if columns is not None else [], or an assignment such as if columns is None: columns = [] before the first use. It stays quiet when None has its own meaning anywhere in the function, and when the function changes the collection in place, because a caller may rely on that. It also leaves out signatures that something else reads or defines: parameters with Annotated, functions with other decorators than staticmethod, classmethod and the contextlib ones, and methods other than constructors in a class with a base class. It skips __call__ even without a base because the callable can implement another signature. For other methods the rule cannot recognize a Protocol implemented structurally. It checks the function body alone, without following callers. Type aliases are not resolved, and tests are not checked.

## Bad

```python
def render(rows: list[Row], columns: list[str] | None = None) -> str:
    names = columns if columns is not None else []
    return table(rows, names)
```

## Good

```python
from collections.abc import Sequence

def render(rows: list[Row], columns: Sequence[str] = ()) -> str:
    return table(rows, columns)
```

## How to fix

Check the public signature and any Protocol first. Keep None if the contract requires it. Where a Protocol defines the signature, name it as a base only if that preserves the class layout and behavior. Before removing None, trace callers, including subclass constructors, and fields that forward None. Update them together. Omit the argument or use the same empty default throughout. If None means something to a caller, handle it there before forwarding the value. Use Sequence[T] = (), Mapping[K, V] = {} or collections.abc.Set[T] = frozenset(). Ruff B006 accepts {} for Mapping, but Pylint W0102 flags the mutable default. Use Mapping[K, V] = MappingProxyType({}) from types for a read-only default in that case. Remove the conversion of None. Copy a value before storing or returning it as mutable: list(columns) or dict(headers). Enable rules: {typing/redundant-optional-collection: hint}, or select typing/redundant-optional-collection.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/redundant-optional-collection`.
