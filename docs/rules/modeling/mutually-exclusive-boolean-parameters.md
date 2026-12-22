# modeling/mutually-exclusive-boolean-parameters

A function rejects setting two boolean parameters together.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Review flag pairs explicitly rejected by a guard for a possible named mode

## Why

Two flags admit four combinations. A direct guard that raises when both are true rejects one of them. Smelt looks for an exact top-level conjunction of two unchanged bool parameters and a single raise. Nested guards, negations, compound conditions, other branch actions and untyped flags stay quiet. So do flags typed bool | None or Optional[bool], because None can carry its own meaning, such as leaving a value unchanged in a partial update. Public interfaces may intentionally retain flags for compatibility.

## Bad

```python
def write(*, append: bool = False, overwrite: bool = False):
    if append and overwrite:
        raise ValueError("Choose one mode")
```

## Good

```python
class Mode(StrEnum):
    CREATE = "create"
    APPEND = "append"
    OVERWRITE = "overwrite"

def write(*, mode: Mode = Mode.CREATE):
    ...
```

## How to fix

Consider a named mode for an internal API. Preserve the default, validation and error semantics. Keep a compatible adapter when callers depend on the public flags. Smelt cannot infer the meaning of the modes.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain modeling/mutually-exclusive-boolean-parameters`.
