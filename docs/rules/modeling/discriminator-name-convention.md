# modeling/discriminator-name-convention

A union tells its members apart by a field other than the configured name.

- **Category:** modeling
- **Activation:** explicit — Enable with rules: {modeling/discriminator-name-convention: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Use the configured field name for the discriminator of a union

## Why

Set rules.modeling/discriminator-name-convention.name to the field name every union should use, such as type or kind. The rule reads two kinds of unions: a Pydantic Field(discriminator="...") on a union written in place, and a module-level alias whose members are project classes that each declare exactly one common field with a different single Literal value. It stays silent when another field could also qualify, when a member is None or a class outside the project, and for unions written only in an annotation without a Field.

## Bad

```python
# modeling/discriminator-name-convention: {name: type}
@dataclass(frozen=True, slots=True)
class Started:
    kind: Literal["started"] = "started"

@dataclass(frozen=True, slots=True)
class Stopped:
    kind: Literal["stopped"] = "stopped"

type Event = Started | Stopped
Message = Annotated[Ping | Pong, Field(discriminator="kind")]
```

## Good

```python
# modeling/discriminator-name-convention: {name: type}
@dataclass(frozen=True, slots=True)
class Started:
    type: Literal["started"] = "started"

@dataclass(frozen=True, slots=True)
class Stopped:
    type: Literal["stopped"] = "stopped"

type Event = Started | Stopped
Message = Annotated[Ping | Pong, Field(discriminator="type")]
```

## How to fix

Rename the field in every member the finding lists, and the discriminator of a Pydantic Field with it. To keep an external key on a Pydantic model, give every member the same alias. Stored or sent data of a dataclass or TypedDict carries the field name, so migrate it or exclude the protocol with a package override.

## Config

- `rules.modeling/discriminator-name-convention.name`
- `overrides`

Explain it in the terminal with `smelt explain modeling/discriminator-name-convention`.
