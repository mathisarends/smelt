# pydantic/mutable-field-in-frozen-model

A frozen Pydantic model declares a mutable collection field.

- **Category:** pydantic
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Use tuples, frozensets and read-only mapping types for frozen Pydantic fields
- **Smell:** A frozen model holds a list, dict or set that callers can still change in place.
- **No smell:** The model deliberately carries a mutable payload.
- **Fix:** Use a tuple for a list, a frozenset for a set and Mapping[K, V] for a dict. A Mapping stops type-checked writes, but the value stays a dict at run time.

## Why

Freezing prevents reassignment. Changing a contained list, dict or set in place can invalidate a field validator without triggering it again. The rule reports each field of a frozen model whose type is a built-in list, dict or set, also in a union or behind a project type alias. It follows frozen=True through project base classes. External bases, unresolved configurations, private attributes and nested collection types are skipped. A mutable payload may be intentional.

## Bad

```python
class Snapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: list[str] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)
```

## Good

```python
class Snapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: tuple[str, ...] = ()
    labels: Mapping[str, str] = Field(default_factory=dict)
```

## How to fix

Consider a tuple for a list and a frozenset for a set. For a dict, annotate the field as Mapping[K, V]: a type checker then rejects writes, but the value stays a dict at run time. Where writes must fail at run time, Annotated[Mapping[K, V], AfterValidator(MappingProxyType)] is stronger, but JSON output then needs a custom serializer and copy.deepcopy fails. When the finding names an alias, change the type in the alias.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain pydantic/mutable-field-in-frozen-model`.
