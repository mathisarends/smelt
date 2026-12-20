# complexity/repeated-numeric-factor

Several functions repeat a numeric factor in at least three calculations.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Review numeric factors repeated in three calculations across multiple functions
- **Smell:** Several functions repeat the same unnamed arithmetic factor.
- **No smell:** A factor repeats within a single formula or a single function.
- **Fix:** Review the factor for a named constant or conversion helper.

## Why

Readers have to reconstruct the meaning of an unnamed conversion factor at every use. This hint groups direct integer and finite float operands of *, / and // within one production module. It skips 0, 1, 2, booleans, named constants, annotations, defaults and lambdas. A connected tree of binary operators counts once per value, even in a chain like 5 * 1024 * 1024. Separate call arguments count independently. At least two function or method bodies must participate, including async and nested definitions. The first literal anchors the finding. JSON evidence lists one location per calculation and stores the value as text to preserve large integers.

## Bad

```python
def memory_bytes(mib):
    return mib * 1_048_576

def limits(tmp, workspace):
    return tmp * 1048576, workspace * 1_048_576
```

## Good

```python
_BYTES_PER_MIB = 1_048_576

def memory_bytes(mib):
    return mib * _BYTES_PER_MIB

def limits(tmp, workspace):
    return memory_bytes(tmp), memory_bytes(workspace)
```

## How to fix

Check whether the calculations share a meaning. If so, name the constant or extract a conversion helper. Preserve the units, bounds and rounding of each calculation. Equal numbers can be unrelated.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/repeated-numeric-factor`.
