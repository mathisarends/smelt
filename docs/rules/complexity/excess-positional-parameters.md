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

Call sites such as connect(user, run, tab, True) do not say which value is which, and swapping two arguments of the same type still type-checks. The max of the rule entry is the limit (5 when omitted); parameters after that limit must be keyword-only so every call names them. self and cls are not counted, nor are *args and **kwargs. Dunder methods, @overload and @override definitions are exempt because their signatures are dictated elsewhere, and tests are not checked. A rule pack can declare HTTP handlers whose arguments are supplied by name. Smelt recognizes module-level handlers on a directly constructed application or router assigned once. Positional-only parameters count like any other positional parameter. When every method of a project Protocol matches, including annotations, the same finding belongs to the Protocol alone. Additional parameters, missing methods, another limit or a contract outside the rule's scope keep the implementation in review. Data protocols and inherited contracts are outside this structural comparison.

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

Insert * after the last allowed positional parameter, then pass the remaining arguments by keyword at every call site. Callbacks whose positional signature is fixed by a framework keep it with a reasoned suppression. Findings carry the * insertion as a suggestion that check --diff --suggestions shows and --fix never applies, because call sites must change too; positional-only parameters and functions with *args get none. Enable it with rules: {complexity/excess-positional-parameters: {state: on, max: 3}}; an entry in a style override's rules refines the limit for that package.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/excess-positional-parameters`.
