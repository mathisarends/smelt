# complexity/excess-branch-statements

A branch body contains more statements than the configured limit.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep each branch in a function within the statement limit; move a longer branch into a named function or exit early
- **Smell:** One branch of a function holds more statements than the configured maximum.
- **No smell:** A short branch, a loop body, or a branch at module or class level.
- **Fix:** Try an early exit for the shorter case first. If you extract a function, check the module's private definition limit and use a named result type for multiple return values.

## Why

A branch that carries a whole phase of the work hides the shape of its function: the reader has to hold the condition in mind until the branch ends. Smelt counts the statements in the body of an `if`, an `elif`, the `else` of an `if` and a `match` `case` in production functions and methods. Statements inside nested compound statements count too. The clauses `elif`, `else`, `except`, `finally` and `case` are not statements; the statements under them count. A nested function or class counts as one statement and its body is not counted. Each branch over the limit is reported, also when it lies inside another reported branch. Branches at module and class level, loop bodies, `with` and `try` blocks and the `else` of a loop or `try` are outside this review. The count does not tell whether the branch is one cohesive step.

## Bad

```python
# With rules: {complexity/excess-branch-statements: {state: on, max: 3}}
def close_order(order: Order, ledger: Ledger) -> Receipt:
    if order.paid:
        ledger.record(order.total)
        order.status = Status.CLOSED
        receipt = Receipt(order.id, order.total)
        notify(order.customer, receipt)
        return receipt
    return refuse(order)
```

## Good

```python
def close_order(order: Order, ledger: Ledger) -> Receipt:
    if not order.paid:
        return refuse(order)
    ledger.record(order.total)
    order.status = Status.CLOSED
    receipt = Receipt(order.id, order.total)
    notify(order.customer, receipt)
    return receipt
```

## How to fix

Try an early exit for the shorter case first. This keeps the long part out of the branch without adding a function. Otherwise, extract a function named after the case it handles. If the module is at its limit for private definitions, move related functions into their own module. For several return values, use a named result type. Preserve the order of side effects. Enable rules: {complexity/excess-branch-statements: on} or select complexity/excess-branch-statements. Set max on the rule or a package override (default 10, minimum 1).

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/excess-branch-statements`.
