# pydantic/mutable-field-in-frozen-model

[Full rule and examples](../../integrations/pydantic/mutable-field-in-frozen-model.md)

## How to fix

Review ownership. Consider tuples or frozensets. A Mapping annotation alone cannot enforce immutability. For mappings consider a defensive copy behind a read-only proxy with explicit serialization. Check defaults, copying, schemas and JSON output before changing a public model.
