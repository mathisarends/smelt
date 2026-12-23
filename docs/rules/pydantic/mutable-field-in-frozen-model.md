# pydantic/mutable-field-in-frozen-model

[Full rule and examples](../../integrations/pydantic/mutable-field-in-frozen-model.md)

## How to fix

Review ownership. Consider a tuple for a list and a frozenset for a set. For a dict, annotate the field as Mapping[K, V] first, also for a JSON payload: Pydantic copies the input during validation and a type checker rejects writes, but the value stays a dict at run time. Where writes must fail at run time, Annotated[Mapping[K, V], AfterValidator(MappingProxyType)] is stronger. It has a cost on a Pydantic model: JSON output needs a custom serializer, and copy.deepcopy fails. Check defaults, copying, schemas and JSON output before changing a public model. When the finding names an alias, change the type in the alias, which repairs every field that uses it.
