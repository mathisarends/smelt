# idioms/loop-invariant-collection

A membership lookup set is rebuilt in a loop from stable immutable inputs.

- **Category:** idioms
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Build a lookup set from stable inputs once, outside the loop

## Why

Building a lookup set again on every iteration can turn one validation pass into quadratic work and obscure a shared domain set. The rule reports a set comprehension on the right of in or not in when a for loop rebuilds it from a tuple that cannot change. The tuple must be a literal, annotated as tuple[T, ...] or a field of a frozen dataclass in the same module. Smelt stays quiet when the loop body contains anything it cannot prove harmless, such as an unknown call, a nested loop or an await. It relies on the annotations and does not prove immutability at run time. Tests are ignored.

## Bad

```python
def validate(wanted: tuple[str, ...], available: tuple[str, ...]):
    for name in wanted:
        if name not in {item for item in available}:
            raise ValueError("Unknown name")
```

## Good

```python
def validate(wanted: tuple[str, ...], available: tuple[str, ...]):
    # Evaluate at the first required check if earlier evaluation matters.
    names = set(available)
    for name in wanted:
        if name not in names:
            raise ValueError("Unknown name")
```

## How to fix

Build the lookup set once and reuse it. Moving the construction before a loop or guard can evaluate code that previously never ran; keep it lazy at the first check when that matters.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain idioms/loop-invariant-collection`.
