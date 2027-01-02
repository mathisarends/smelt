# modeling/missing-dataclass-option

A dataclass does not set an option its package requires.

- **Category:** modeling
- **Activation:** explicit — Enable with rules: {modeling/missing-dataclass-option: on}.
- **Automatic fix:** none; repair by hand
- **Guide:** Set the dataclass options the package requires

## Why

Whether a dataclass is frozen, uses slots or takes keyword-only arguments changes how callers may use it, yet codebases drift between the forms without anyone being able to tell which deviations are deliberate. rules.modeling/missing-dataclass-option.required lists the options, any of frozen, slots and kw_only, that every production @dataclass in the package must set to True. An explicit frozen=False documents an intentionally mutable record when Smelt sees a write that reaches an instance or may reach one: the receiver comes from an expression that names the class, such as a factory call or a union, and the class declares the attribute. A field name alone is no evidence. Missing slots is not reported when a base class comes from outside the project or the class has a functools.cached_property. The hint names the write, but Smelt does not see setattr, writes in tests or outside the project, and untyped parameters.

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

Review each option before editing the decorator; no fix is applied automatically. Check positional callers before kw_only, and dynamic attributes and uses of instance.__dict__ before slots. Keep dataclass bases and subclasses consistently frozen or mutable. For deliberate mutation, declare frozen=False if the hint names a write; otherwise document why the record must stay mutable.

## Config

- `rules.modeling/missing-dataclass-option.required`
- `overrides`

Explain it in the terminal with `smelt explain modeling/missing-dataclass-option`.
