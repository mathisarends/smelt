# modeling/excess-literal-key-lookups

A call fills three or more named arguments with get() reads of one mapping.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Decode a mapping with known keys into a record once; do not fill a call with get() reads of its string keys
- **Smell:** A misspelled key silently yields None and drops a field.
- **No smell:** Keep an adapter that is the only place an external format with optional keys is read.
- **Fix:** Name the keys as fields of a model, dataclass or TypedDict and read those.

## Why

PowerMeter(power_key=key_of(found.get('power')), ...) names its fields, but the input schema lives in the string keys. A typo such as found.get('voltge') yields None and silently drops the value, and a type checker cannot check the spelling. The rule reports a call when at least three of its keyword arguments read different literal keys with get() from the same mapping. The mapping must be recognizable from its annotation or construction in the function. found['power'], which raises on a misspelled key, a TypedDict and tests are not reported.

## Bad

```python
def meter(found: dict[str, NumericExpose]) -> PowerMeter:
    return PowerMeter(
        power_key=key_of(found.get('power')),
        energy_key=key_of(found.get('energy')),
        voltage_key=key_of(found.get('voltage')),
    )
```

## Good

```python
class PowerFeatures(BaseModel):
    power: NumericExpose | None = None
    energy: NumericExpose | None = None
    voltage: NumericExpose | None = None

def meter(features: PowerFeatures) -> PowerMeter:
    return PowerMeter(
        power_key=key_of(features.power),
        energy_key=key_of(features.energy),
        voltage_key=key_of(features.voltage),
    )
```

## How to fix

Name the known keys once where the input is decoded, in a model, dataclass or TypedDict, and read them as fields. Read a key the input always carries as found['power'], so that a wrong name fails. An adapter may already be the one place that names the optional keys of an external format: check the spelling and suppress the finding with a reason.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain modeling/excess-literal-key-lookups`.
