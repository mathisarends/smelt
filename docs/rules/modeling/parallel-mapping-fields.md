# modeling/parallel-mapping-fields

Mapping fields of one class share a key and are changed by the same methods.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Store values that share a key and change together as one record per key, not in parallel mappings
- **Smell:** A later change updates one mapping and leaves a stale entry in the other.
- **No smell:** Keep independent caches and secondary indexes in separate mappings.
- **Fix:** Store one record per key in a single mapping.

## Why

A registry that stores a device in _devices and its source in _device_entries has to keep both mappings in step. A later change that updates one of them leaves a stale entry behind. The rule reports mapping fields of one class when a method uses them with the same key and every method outside construction that changes one of them changes the others in the same ways. Fields that change differently, such as a cache and its requests in flight, are not reported. The rule does not see changes made from another class and cannot prove that the fields form one record.

## Bad

```python
class Entity:
    def __init__(self) -> None:
        self.values: dict[str, object] = {}
        self.updated_at: dict[str, datetime] = {}

    def merge(self, payload: Mapping[str, object], at: datetime) -> None:
        for key, value in payload.items():
            self.values[key] = value
            self.updated_at[key] = at
```

## Good

```python
@dataclass(frozen=True, slots=True)
class Reading:
    value: object
    updated_at: datetime

class Entity:
    def __init__(self) -> None:
        self.readings: dict[str, Reading] = {}

    def merge(self, payload: Mapping[str, object], at: datetime) -> None:
        for key, value in payload.items():
            self.readings[key] = Reading(value, at)
```

## How to fix

If the entries share a lifetime, store one record per key in a single mapping and update every reader and writer in the same change. Keep the behavior for missing keys and any cleanup of removed entries. Independent caches and secondary indexes may stay separate with a reasoned suppression.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain modeling/parallel-mapping-fields`.
