# modeling/forbidden-class-affix

A class definition uses a prefix or suffix forbidden by the naming policy.

- **Category:** modeling
- **Activation:** policy — Enabled when style or a package override sets forbidden_class_affixes. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Name classes after their responsibility without a forbidden prefix or suffix

## Why

BaseService and MessageBase name a position in an inheritance hierarchy rather than the abstraction's responsibility. The rule checks all class definitions in production modules. The default forbids Base; style.forbidden_class_affixes sets other affixes for the project or a package, and an empty list lifts the restriction. Matching is case-sensitive and respects word starts, so Database remains valid with Data configured. This is a naming convention, not an inheritance ban: inheriting from an imported BaseModel is allowed.

## Bad

```python
class BaseRepository:
    ...

class _MessageBase:
    ...

class SqlRepository(BaseRepository):
    ...
```

## Good

```python
class Repository:
    ...

class Message:
    ...

class SqlRepository(Repository):
    ...
```

## How to fix

Choose a name describing the class's responsibility or contract, then update references and deliberate exports. Preserve inheritance where it serves the design. A reasoned suppression can preserve a published name.

## Config

- `rules`
- `style.forbidden_class_affixes`
- `overrides`

Explain it in the terminal with `smelt explain modeling/forbidden-class-affix`.
