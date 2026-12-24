# complexity/excess-branch-statements

A branch body contains more statements than the configured limit.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Keep each branch in a function within the statement limit; move a longer branch into a named function or exit early
- **Smell:** One branch of a function holds more statements than the configured maximum.
- **No smell:** A short branch, a loop body, or a branch at module or class level.
- **Fix:** Move the branch into a function named after its case, or handle the shorter case first with an early exit.

## Why

A branch that carries a whole phase of the work hides the shape of its function: the reader has to hold the condition in mind until the branch ends. Smelt counts the statements in the body of an `if`, an `elif`, the `else` of an `if` and a `match` `case` in production functions and methods. Statements inside nested compound statements count too. The clauses `elif`, `else`, `except`, `finally` and `case` are not statements; the statements under them count. A nested function or class counts as one statement and its body is not counted. Each branch over the limit is reported, also when it lies inside another reported branch. Branches at module and class level, loop bodies, `with` and `try` blocks and the `else` of a loop or `try` are outside this review. The count does not tell whether the branch is one cohesive step.

## Bad

```python
# With rules: {complexity/excess-branch-statements: {severity: hint, max: 3}}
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

Move the branch into a function named after the case it handles. When the other case is short, handle that one first with an early exit so the long part stops being a branch. Keep the order of side effects. Enable rules: {complexity/excess-branch-statements: hint} or select complexity/excess-branch-statements. Set max on the rule or a package override (default 10, minimum 1).

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/excess-branch-statements`.
