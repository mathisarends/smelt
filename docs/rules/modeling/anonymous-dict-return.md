# modeling/anonymous-dict-return

A function returns an anonymous dictionary with fixed fields.

- **Category:** modeling
- **Activation:** policy — Enabled when style or a package override sets anonymous_dict_min_keys. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Name fixed-field records with a dataclass or a model and serialize at the boundary
- **Smell:** Callers must know an undocumented set of field names to read the result.
- **No smell:** Keep genuine lookups or serialized output and document the reason for a local exception.
- **Fix:** Use a dataclass for an internal value or a Pydantic model for validation, preserving any required mapping interface.

## Why

Fixed fields can be hard to discover and type-check when they only appear as string keys in a dictionary literal. Smelt requires at least three distinct literal string keys by default, with no unpacking or computed keys. The function can return the literal directly or return a name assigned that literal in the same block. Only simple standalone calls with name arguments can intervene, such as save_user(user). A call on the dictionary itself stops the lookup. Called code may still mutate it. The rule checks unannotated functions and conventional dictionary or mapping return annotations with string keys. It also checks project aliases of untyped mappings, including imported aliases marked with # smelt: open-mapping. The declaration describes the type and does not excuse a fixed literal. Named records such as TypedDict stay quiet, as do dict comprehensions, dunder methods, common serializers including to_json and to_dict, and recognized override and overload decorators. A broad dict[str, Any] annotation alone is insufficient evidence of a fixed record. Use a package rule override for other serialization boundaries.

## Bad

```python
def totals() -> dict[str, int]:
    return {'orders': 3, 'units': 4, 'cents': 1500}
```

## Good

```python
from dataclasses import dataclass

@dataclass(frozen=True, slots=True)
class Totals:
    orders: int
    units: int
    cents: int

def totals() -> Totals:
    return Totals(orders=3, units=4, cents=1500)
```

## How to fix

Use a frozen dataclass for an internal value or a Pydantic model for validation. For output from a validated model, return model.model_dump(include={...}) and check aliases and serialization. This also satisfies pydantic/prefer-model. Use TypedDict for a required mapping interface only where the policy accepts it.

## Config

- `rules`
- `rules.modeling/anonymous-dict-return.min_keys`
- `overrides`

Explain it in the terminal with `smelt explain modeling/anonymous-dict-return`.
