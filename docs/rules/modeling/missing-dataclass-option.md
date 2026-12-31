# modeling/missing-dataclass-option

A dataclass does not set an option its package requires.

- **Category:** modeling
- **Activation:** explicit — Enable with rules: {modeling/missing-dataclass-option: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Set the dataclass options the package requires

## Why

Whether a dataclass is frozen, uses slots or takes keyword-only arguments changes how callers may use it, yet codebases drift between the forms without anyone being able to tell which deviations are deliberate. rules.modeling/missing-dataclass-option.required lists the options, any of frozen, slots and kw_only, that every production @dataclass in the package must set to True. An explicit frozen=False together with a visible write to the instance documents an intentionally mutable record. Missing slots is not reported when a base class comes from outside the project or the class has a functools.cached_property. The hint names a visible write, but Smelt does not see setattr, writes in tests or outside the project, and values that lose their type.

## Bad

```python
@dataclass(frozen=True)
class Policy:
    timeout_seconds: float
```

## Good

```python
@dataclass(frozen=True, slots=True)
class Policy:
    timeout_seconds: float
```

## How to fix

Review each option before editing the decorator; no fix is applied automatically. Check positional callers before kw_only, and dynamic attributes and uses of instance.__dict__ before slots. Keep dataclass bases and subclasses consistently frozen or mutable. For deliberate mutation, declare frozen=False if Smelt can see the write; otherwise document why the record must stay mutable.

## Config

- `rules.modeling/missing-dataclass-option.required`
- `overrides`

Explain it in the terminal with `smelt explain modeling/missing-dataclass-option`.
