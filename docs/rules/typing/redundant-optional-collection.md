# typing/redundant-optional-collection

A parameter accepts None only to replace it with an empty collection.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Default an optional collection to an empty immutable one, Sequence[T] = (), instead of None
- **Smell:** None and an empty collection mean the same, and the function converts one into the other.
- **No smell:** None means not supplied or unknown, or a framework, base class or Protocol defines the signature.
- **Fix:** Use Sequence[T] = () or Mapping[K, V] = {} and remove the conversion.

## Why

None and an empty collection then mean the same. Callers have to wonder whether they differ, and the function needs an extra step before it can use the value. An immutable empty default says it in the signature. The rule reports a parameter with the default None whose annotation holds only collections and None, when every use replaces None with an empty collection: columns or [], columns if columns is not None else [], or an assignment such as if columns is None: columns = [] before the first use. It stays quiet when None has its own meaning anywhere in the function, and when the function changes the collection in place, because a caller may rely on that. It also leaves out signatures that something else reads or defines: parameters with Annotated, functions with other decorators than staticmethod, classmethod and the contextlib ones, and methods other than constructors in a class with a base class. A class that implements a Protocol without naming it as a base is not recognized. Type aliases are not resolved, and tests are not checked.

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

Remove None from the annotation and use an empty default: Sequence[T] = (), Mapping[K, V] = {} or collections.abc.Set[T] = frozenset(). The read-only types keep the shared default safe; Ruff's B006 accepts {} only for a Mapping. Remove the replacement of None. Where the value is stored or returned as a mutable collection, copy it: list(columns) or dict(headers). A caller that passes None now omits the argument. Enable rules: {typing/redundant-optional-collection: hint}, or select typing/redundant-optional-collection.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/redundant-optional-collection`.
