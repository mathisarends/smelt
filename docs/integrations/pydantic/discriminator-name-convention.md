# pydantic/discriminator-name-convention

A Pydantic union uses a discriminator field other than the configured name.

- **Category:** pydantic
- **Activation:** policy — Enabled when style or a package override sets discriminator_name.
- **Severity when active:** error
- **Automatic fix:** none; repair by hand
- **Guide:** Use the configured Python field name for Pydantic union discriminators

## Why

Set style.discriminator_name to a Python field name such as type or kind. A package override can choose another name. Only literal strings in resolved Pydantic Field calls on explicit unions are checked, including Annotated metadata and annotated field defaults. Callable discriminators, computed names, type aliases hiding a union and shadowed imports are skipped.

## Bad

```python
# style: {discriminator_name: type}
Event = Annotated[Started | Stopped, Field(discriminator="kind")]
```

## Good

```python
# style: {discriminator_name: type}
class Started(BaseModel):
    type: Literal["started"] = Field(alias="kind")

class Stopped(BaseModel):
    type: Literal["stopped"] = Field(alias="kind")

Event = Annotated[Started | Stopped, Field(discriminator="type")]
```

## How to fix

Update every variant and its discriminator together. To keep an external key, use the same alias on every variant as above. Verify validation, by-alias output and generated schema. Exclude incompatible protocols or configure a package override.

## Config

- `style.discriminator_name`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/discriminator-name-convention`.
