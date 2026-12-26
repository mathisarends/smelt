# modeling/missing-dataclass-option

A dataclass does not set an option its package requires.

- **Category:** modeling
- **Activation:** policy — Enabled when style or a package override sets dataclass_options, including [].
- **Automatic fix:** some findings carry a fix
- **Guide:** Set the dataclass options the package requires

## Why

Whether a dataclass is frozen, uses slots or takes keyword-only arguments changes how callers may use it, yet codebases drift between @dataclass, @dataclass(frozen=True) and @dataclass(frozen=True, slots=True) without anyone being able to tell which deviations are deliberate. A style override lists dataclass_options, any of frozen, slots and kw_only, and every production @dataclass in the package must set each of them to True. An option that is missing or explicitly False is reported; a non-literal value is not judged. Missing slots is not reported when a base class comes from outside the project, such as a third-party or builtin class without __slots__, because slots save nothing there; bases from abc and typing still count. It is also not reported for classes with a functools.cached_property, which needs an instance __dict__. Nested packages can set their own list, and [] lifts the requirement. Tests are not checked.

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

Add the missing options to the decorator. A dataclass that must stay mutable or unslotted keeps a reasoned suppression, or lives in a package whose contract sets its own dataclass_options. check --fix --unsafe-fixes skips decorators with **options. Across analyzed production modules, Smelt looks for writes through self, parameters and variables annotated with the class, and names assigned a direct constructor call. A visible write blocks frozen=True and the finding names its location. The fix can still add slots=True for declared fields. The frozen requirement remains in force. Replace the instance or explain why it must stay mutable. For slots=True, replace vars(instance) and instance.__dict__ with explicit fields. Review mutable fields, indirect aliases, dynamic writes such as setattr, factory results without annotations and external callers manually. Enable it with style: {dataclass_options: [frozen, slots]}, or for one package with the same option in a style override.

## Config

- `style.dataclass_options`
- `overrides`

Explain it in the terminal with `smelt explain modeling/missing-dataclass-option`.
