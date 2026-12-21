# pydantic/discriminator-name-convention

[Full rule and examples](../../integrations/pydantic/discriminator-name-convention.md)

## How to fix

Update every variant and its discriminator together. To keep an external key, use the same alias on every variant as above. Verify validation, by-alias output and generated schema. Exclude incompatible protocols or configure a package override.
