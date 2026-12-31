# modeling/prefer-str-enum-discriminator

Prefer StrEnum members for string tags in discriminated unions.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Use StrEnum members for the string tags of discriminated unions

## Why

Discriminated union variants often repeat protocol strings in Literal annotations, field defaults and dispatch code. A shared StrEnum gives those values one named definition while Literal[EventType.MEMBER] preserves each variant's narrow type. The rule requires a resolved union of at least two project classes. An explicit Field(discriminator=...) names the tag. A top-level union alias can also establish it through one shared field with distinct single-value Literal annotations. A field named type, kind or tag alone is insufficient. Requires Python 3.11 or later.

## Bad

```python
from typing import Literal

class Started:
    kind: Literal["started"]

class Finished:
    kind: Literal["finished"]

Event = Started | Finished
```

## Good

```python
from enum import StrEnum
from typing import Literal

class EventKind(StrEnum):
    STARTED = "started"
    FINISHED = "finished"

class Started:
    kind: Literal[EventKind.STARTED]

class Finished:
    kind: Literal[EventKind.FINISHED]

Event = Started | Finished
```

## How to fix

For variants in one protocol, define or reuse a shared StrEnum and use the same member in the annotation and the default. Keep explicit string values, because auto() may change the wire contract. If the variants belong to different features that each own one value, keep the literal with a reasoned suppression: a shared enum would force the core to list every feature.

## Config

- `rules`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain modeling/prefer-str-enum-discriminator`.
