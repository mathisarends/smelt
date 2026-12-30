# typing/redundant-optional-collection

A parameter accepts None only to replace it with an empty collection.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Use an empty collection default only when the signature and callers permit it
- **Smell:** None and an empty collection mean the same, and the function converts one into the other.
- **No smell:** None means not supplied or unknown, or a framework, base class or Protocol defines the signature.
- **Fix:** Check callers and fields that forward None before switching to an empty default.

## Why

None and an empty collection then mean the same. Callers have to wonder whether they differ, and the function needs an extra step before it can use the value. The rule reports a collection parameter with the default None when every use replaces None with an empty collection, such as columns or []. It stays quiet when None has its own meaning in the function, when the function changes the collection in place, and for methods other than constructors in a class with a base class, which may dictate the signature. It checks the function body alone, without following callers.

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

Check the public signature and any Protocol first, and trace callers and fields that forward None. Then use Sequence[T] = (), Mapping[K, V] = {} or collections.abc.Set[T] = frozenset() and remove the conversion. If Pylint W0102 flags {}, use MappingProxyType({}). Copy a value before storing or returning it as mutable.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/redundant-optional-collection`.
