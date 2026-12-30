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

Fixed fields are hard to discover and type-check when they only appear as string keys in a dictionary literal. The rule reports a function that returns a literal with at least three distinct string keys, directly or through a name assigned in the same block. It checks functions without a return annotation or with a plain dictionary or mapping annotation. TypedDict results, dict comprehensions, unpacked or computed keys and common serializers such as to_dict and to_json stay quiet. A broad dict[str, Any] annotation alone is not enough evidence of a fixed record.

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

Use a frozen dataclass for an internal value or a Pydantic model for validation. For output from a validated model, return model.model_dump(include={...}) and check aliases and serialization. Use TypedDict for a required mapping interface only where the policy accepts it.

## Config

- `rules`
- `rules.modeling/anonymous-dict-return.min_keys`
- `overrides`

Explain it in the terminal with `smelt explain modeling/anonymous-dict-return`.
