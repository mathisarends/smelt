# modeling/misplaced-discriminator

A member of a discriminated union declares its discriminator at another place among its fields than configured.

- **Category:** modeling
- **Activation:** policy — Enabled when style or a package override sets discriminator_position.
- **Severity when active:** error
- **Automatic fix:** none; repair by hand
- **Guide:** Declare the discriminator of a union member at the configured end of its fields

## Why

Set style.discriminator_position to first or last. A package override can choose the other value. The rule reads the same unions as modeling/discriminator-name-convention: a literal Pydantic Field(discriminator="...") on a union written in place, and a top-level alias whose members are project classes that each declare the same field with a different single Literal value. The limits of that rule apply here too.

Each member class is reported once, at the discriminator, when that field is not the first or the last of the fields the class declares in its own body. ClassVar, dataclasses.InitVar and the KW_ONLY marker are no fields. In a Pydantic model, neither are model_config and names with a leading underscore. Inherited fields do not count, and a class with one field is never reported. A member of a declared union is checked only if it declares the named field itself.

The rule knows the constructor rule of dataclasses and attrs classes: a field with a default cannot precede a required field, unless it is declared with init=False or the field or class is keyword-only. When the move would break that, the finding says so. It does not know the same rule of NamedTuple and msgspec.Struct.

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

Move the discriminator to the configured end of the class's own fields. In a dataclass, a field with a default can stand before required fields only as field(default=..., init=False) or in a keyword-only class (kw_only=True); a required field can stand after fields with defaults only in a keyword-only class. Field order is also the order of positional arguments, class patterns and serialized output, so check constructor calls, match statements and stored or compared output. Exclude a package with an override.

## Config

- `style.discriminator_position`
- `overrides`

Explain it in the terminal with `smelt explain modeling/misplaced-discriminator`.
