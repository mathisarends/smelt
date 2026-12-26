# complexity/inline-conditional-argument

A multiline conditional expression is passed directly to a call.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Name multiline conditional expressions before passing them to a call

## Why

A decision spread across lines can hide the surrounding arguments. Only line breaks inside `a if test else b` count. Wrapping the call or the enclosing parentheses alone is fine. A formatter can change the result. Chained comparisons and assert messages are skipped. Smelt checks direct positional and named keyword arguments in production code. It skips starred arguments, lambdas, comprehension bodies, conditional branches, boolean operators and while tests. Moving a value out of these contexts can change when or how often it is evaluated.

## Bad

```python
notify(
    retry_at=schedule.next_attempt_at
    if schedule.status == "waiting_for_another_attempt"
    else None
)
```

## Good

```python
retry_at = (
    schedule.next_attempt_at
    if schedule.status == "waiting_for_another_attempt"
    else None
)
notify(retry_at=retry_at)
```

## How to fix

Bind the whole conditional so that only the chosen branch runs. Preserve the order of callable lookup and argument evaluation. Smelt suggests a keyword as a local name only when the module neither reads nor binds that name. There is no automatic rewrite.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/inline-conditional-argument`.
