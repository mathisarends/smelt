# typing/untyped-dict-field

A record declares a dictionary without field types as one of its fields.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Name nested fields or explain an open mapping on its type alias
- **Smell:** The type of a nested dictionary leaves its field names unchecked.
- **No smell:** Use dict[str, JsonValue] for JSON or declare an open mapping with # smelt: open-mapping -- <reason> above its type alias.
- **Fix:** Name the content in a dataclass, a Pydantic model or a TypedDict.

## Why

A record names its fields so that readers and the type checker know them. A dictionary with values of Any or object does not name its keys. The rule reports fields of dataclasses, attrs classes, Pydantic models, NamedTuple, TypedDict and msgspec.Struct that hold a dictionary with string keys and values of Any or object, or a bare dict, also behind a project alias. Attributes of other classes are internal state and stay quiet. When someone else decides the keys, dict[str, JsonValue] states that the content is JSON. For arbitrary Python values, put # smelt: open-mapping -- <reason> directly above the module-level type alias.

## Bad

```python
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True)
class Customer:
    name: str
    address: dict[str, Any]
```

## Good

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class Address:
    street: str
    city: str

@dataclass(frozen=True)
class Customer:
    name: str
    address: Address
```

## How to fix

Declare the content as a record of its own, or reuse the one its producer already has. Review stored data before a Pydantic model starts to validate a field it used to pass through. Remove the directive when the alias gains a precise value type.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/untyped-dict-field`.
