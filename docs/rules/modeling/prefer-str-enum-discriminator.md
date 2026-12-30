# modeling/prefer-str-enum-discriminator

Prefer StrEnum members for single-string class discriminator fields.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Use StrEnum members for string discriminator fields

## Why

Discriminated union variants often repeat protocol strings in Literal annotations, field defaults and dispatch code. A shared StrEnum gives those values one named definition while Literal[EventType.MEMBER] preserves each variant's narrow type. The rule reports class fields named type, kind or tag whose Literal contains exactly one raw string, in dataclasses, models and TypedDicts. The field shape is a review candidate, not proof of union membership. The rule is quiet when the declared Python minimum is below 3.11.

## Bad

```python
from dataclasses import dataclass, field
from typing import Literal

@dataclass
class CheckpointExtension:
    tag: str
    data: dict[str, object]
    type: Literal["checkpoint.extension"] = field(default="checkpoint.extension", kw_only=True)
```

## Good

```python
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

class EventType(StrEnum):
    CHECKPOINT_EXTENSION = "checkpoint.extension"

@dataclass
class CheckpointExtension:
    tag: str
    data: dict[str, object]
    type: Literal[EventType.CHECKPOINT_EXTENSION] = field(default=EventType.CHECKPOINT_EXTENSION, kw_only=True)
```

## How to fix

For variants in one protocol, define or reuse a shared StrEnum and use the same member in the annotation and the default. Keep explicit string values, because auto() may change the wire contract. If the variants belong to different features that each own one value, keep the literal with a reasoned suppression: a shared enum would force the core to list every feature.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain modeling/prefer-str-enum-discriminator`.
