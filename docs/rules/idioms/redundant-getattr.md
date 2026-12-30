# idioms/redundant-getattr

A literal getattr or hasattr reads an attribute that the receiver's declared project type always has.

- **Category:** idioms
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Read attributes the declared type guarantees directly instead of through getattr or hasattr
- **Smell:** getattr or hasattr with a literal name reads an attribute that every declared type of the receiver always has.
- **No smell:** An attribute that is meant to be optional: declare it optional on the class and keep the reflection.
- **Fix:** Read the attribute directly and replace a hasattr check by the branch it guarded; then drop checks on the value that the declared type settles.

## Why

getattr(obj, 'name', default) and hasattr(obj, 'name') suggest that the attribute can be missing and hide the access from the type checker. When every project class of the receiver's declared type declares the attribute, the plain read behaves the same and stays checked. The rule reads the type from annotations, constructor calls and annotated project functions in production modules. Receivers typed Any, Optional, a type parameter or an outside class stay quiet, and so do classes with __getattr__ or __slots__. Attributes added by setattr, monkeypatching or metaclasses are not seen.

## Bad

```python
def last_activity(entries: tuple[UserMessage | ToolCall, ...]) -> datetime:
    latest = datetime.min
    for entry in entries:
        created_at = getattr(entry, "created_at", None)
        if isinstance(created_at, datetime) and created_at > latest:
            latest = created_at
    return latest
```

## Good

```python
def last_activity(entries: tuple[UserMessage | ToolCall, ...]) -> datetime:
    latest = datetime.min
    for entry in entries:
        if entry.created_at > latest:
            latest = entry.created_at
    return latest
```

## How to fix

Read the attribute directly, and replace hasattr checks by the branch they guarded. Then drop checks on the value that the declared type already settles. When the attribute is meant to be optional, declare it optional in the class and keep the reflection.

## Config

- `rules`

Explain it in the terminal with `smelt explain idioms/redundant-getattr`.
