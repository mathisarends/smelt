# pydantic/prefer-model

[Full rule and examples](../../integrations/pydantic/prefer-model.md)

## How to fix

Validate input with the project's Pydantic base and use attribute access. For a purely internal value, consider a frozen dataclass. Check numeric coercion, aliases, key order and serialization before changing the contract. Use model_dump(include={...}) to select output fields from an existing model.
