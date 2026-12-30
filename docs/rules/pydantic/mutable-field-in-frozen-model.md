# pydantic/mutable-field-in-frozen-model

[Full rule and examples](../../integrations/pydantic/mutable-field-in-frozen-model.md)

## How to fix

Consider a tuple for a list and a frozenset for a set. For a dict, annotate the field as Mapping[K, V]: a type checker then rejects writes, but the value stays a dict at run time. Where writes must fail at run time, Annotated[Mapping[K, V], AfterValidator(MappingProxyType)] is stronger, but JSON output then needs a custom serializer and copy.deepcopy fails. When the finding names an alias, change the type in the alias.
