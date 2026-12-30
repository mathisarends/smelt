# typing/untyped-dict-return

A function declares a dictionary without field types as its result.

- **Category:** typing
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Return named records or explain an open mapping on its type alias
- **Smell:** Callers read string keys that no type checker compares with the producer.
- **No smell:** Use dict[str, JsonValue] for JSON or put # smelt: open-mapping -- <reason> above an explicit mapping alias.
- **Fix:** Name the fields in a dataclass, a Pydantic model or a TypedDict.

## Why

Any permits unchecked operations on values. The value type object requires narrowing, but neither type catches misspelled keys. The rule reports return annotations that hold a dictionary with string keys and values of Any or object, or a bare dict, anywhere in the type and behind a project alias. Serializers such as to_dict and model_dump, dunder methods and overrides are skipped, and typed values such as dict[str, int] stay quiet. A # smelt: open-mapping -- <reason> directly above a module-level type alias marks a mapping whose keys someone else decides.

## Bad

```python
from typing import Any

def screen(entry: Entry) -> dict[str, Any]:
    return {'id': entry.id, 'title': entry.title}
```

## Good

```python
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Screen:
    id: str
    title: str

def screen(entry: Entry) -> Screen:
    return Screen(id=entry.id, title=entry.title)
```

## How to fix

Return a frozen dataclass for an internal value, a Pydantic model where the data needs validation or a TypedDict where callers need a mapping, and update the callers that read string keys. Serialize at the boundary.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain typing/untyped-dict-return`.
