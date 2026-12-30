# modeling/misplaced-discriminator

A member of a discriminated union declares its discriminator at another place among its fields than configured.

- **Category:** modeling
- **Activation:** policy — Enabled when style or a package override sets discriminator_position.
- **Automatic fix:** none; repair by hand
- **Guide:** Declare the discriminator of a union member at the configured end of its fields

## Why

Set style.discriminator_position to first or last. The rule reads the same unions as modeling/discriminator-name-convention and reports each member class once when its discriminator is not at that end of the fields declared in its own body. ClassVar, InitVar and model_config are no fields, and a class with one field is never reported. When the move would put a default before a required field in a dataclass or attrs class, the finding says so.

## Bad

```python
# style: {discriminator_position: first}
@dataclass(frozen=True, slots=True)
class Started:
    sensor: str
    kind: Literal["started"] = field(default="started", init=False)

@dataclass(frozen=True, slots=True)
class Stopped:
    reason: str
    kind: Literal["stopped"] = field(default="stopped", init=False)

type Event = Started | Stopped
```

## Good

```python
# style: {discriminator_position: first}
@dataclass(frozen=True, slots=True)
class Started:
    kind: Literal["started"] = field(default="started", init=False)
    sensor: str

@dataclass(frozen=True, slots=True)
class Stopped:
    kind: Literal["stopped"] = field(default="stopped", init=False)
    reason: str

type Event = Started | Stopped
```

## How to fix

Move the discriminator to the configured end of the class's own fields. In a dataclass, a field with a default can stand before required fields only with init=False or in a keyword-only class. Field order is also the order of positional arguments, class patterns and serialized output, so check those uses.

## Config

- `style.discriminator_position`
- `overrides`

Explain it in the terminal with `smelt explain modeling/misplaced-discriminator`.
