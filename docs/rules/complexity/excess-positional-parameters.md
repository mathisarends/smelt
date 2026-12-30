# complexity/excess-positional-parameters

A function accepts more positional parameters than its package allows.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** some findings carry a fix
- **Guide:** Keep positional parameters within the package limit; make the rest keyword-only with *
- **Smell:** A call passes several bare positional values, so it does not show which value is which.
- **No smell:** Dunder methods, overloads, overrides, pack-declared HTTP handlers and test code are exempt. self and cls do not count.
- **Fix:** Make parameters beyond the limit keyword-only with * and update all callers.

## Why

Call sites such as connect(user, run, tab, True) do not say which value is which, and swapping two arguments of the same type still type-checks. The rule reports a function with more positional parameters than max (5 when omitted), so that calls name the rest. self, cls, *args and **kwargs do not count. Signatures dictated elsewhere are exempt, such as dunder methods and @override definitions, and tests are not checked. When every method of a project Protocol matches, the finding belongs to the Protocol alone.

## Bad

```python
def connect(user_id: UUID, run_id: UUID, tab_id: UUID) -> None:
    ...
```

## Good

```python
def connect(user_id: UUID, *, run_id: UUID, tab_id: UUID) -> None:
    ...
```

## How to fix

Insert * after the last allowed positional parameter, then pass the remaining arguments by keyword at every call site. check --diff --suggestions shows the insertion; --fix never applies it because call sites must change too. Keep a callback whose signature a framework fixes with a reasoned suppression.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/excess-positional-parameters`.
