# pydantic/prefer-model

[Full rule and examples](../../integrations/pydantic/prefer-model.md)

## How to fix

Use the project's Pydantic base and validate incoming data at the boundary. For output from an existing model, return model.model_dump(include={...}) to select the required fields without rebuilding a dictionary. This also satisfies modeling/anonymous-dict-return. Review required fields, aliases, serialization and consumers before changing a mapping to an object.
