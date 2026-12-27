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

A record names its fields so that readers and the type checker know them. Any allows unchecked operations. The value type object requires narrowing, but neither type names the keys. This opt-in rule reads the fields of dataclasses, attrs classes, Pydantic models, NamedTuple, TypedDict and msgspec.Struct, also where a class gets them through project base classes. It reports the same types as typing/untyped-dict-return: a dictionary or mapping with string keys and values of Any or object, or a bare dict, anywhere in the annotation and behind a project alias. ClassVar and InitVar, private attributes of Pydantic models and dunder names stay quiet, and so do the attributes of other classes, which are internal state. Value types include quoted annotations, unions, Optional and the first argument of Annotated. A list[Any] value is still a list. Arguments of a tool call, JSON Schema, metadata and the payloads of an external API have keys that someone else decides. In such a field, dict[str, JsonValue] states that the content is JSON and makes readers check a value before they use it. For arbitrary Python values, put # smelt: open-mapping -- <reason> directly above the module-level type or TypeAlias declaration that defines the open mapping. Imports, re-exports and derived aliases carry that declaration. An unrelated mapping in the same field still gets checked.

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

Declare the content as a record of its own, or reuse the one its producer already has. Where someone else decides the keys, use dict[str, JsonValue] from Pydantic or a JSON type of the project. Review stored data before a Pydantic model starts to validate a field it used to pass through. Explain an open mapping once on its alias. Remove the directive when the alias gains a precise value type.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/untyped-dict-field`.
