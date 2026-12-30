# Using Smelt with Ruff

Write code that satisfies both tools where their checks meet. The examples use
[Smelt Policy](policy.md) and Ruff 0.17.8.

## Where checks overlap

| Ruff | Smelt |
| --- | --- |
| `SIM102` | [Boolean terms](rules/complexity/excess-boolean-terms.md) |
| `PERF401` | [Comprehension steps](rules/complexity/excess-comprehension-steps.md) |
| `UP046` | [Inline type parameters](rules/typing/prefer-inline-type-parameters.md) |
| `PYI034` | [Self returns](rules/typing/prefer-self-return.md) |
| `ASYNC110` | [Unbounded waits](rules/tests/unbounded-wait.md) |
| `PLC0415` | [Eager optional imports](rules/architecture/eager-optional-import.md) |

`ruff check --show-settings path/to/file.py` shows which of them your project selects.

## Keep evaluation order

```python
def reserve(order, stock):
    if not order.active or not order.paid:
        return
    if stock.ready and stock.available and stock.local:
        stock.reserve(order)
```

`SIM102` asks to merge nested conditions, but five terms exceed Smelt's limit. The
early return keeps stock reads conditional.

## Keep later work running

```python
def process(order, stock, log):
    eligible = order.active and order.paid
    if eligible and stock.ready and stock.available and stock.local:
        stock.reserve(order)
    log.record(order)
```

Name the first decision instead of returning when later work must run for every
order.

## Name a conditional argument

```python
def send(schedule, notify):
    retry_at = (
        schedule.next_attempt_at
        if schedule.status == "waiting_for_another_attempt"
        else None
    )
    notify(retry_at=retry_at)
```

Smelt reports the conditional inside the call. Moving it out evaluates it before the
other arguments.

## Extract the step of a loop

```python
def names(items):
    return [_name_for(item) for item in items]


def _name_for(item):
    return item.label() if item.ready else item.fallback()
```

`PERF401` asks for a comprehension, and Smelt rejects a nontrivial conditional inside
it. The function satisfies both.

## Declare type parameters inline

```python
class Box[T]:
    pass
```

Both tools report `class Box(Generic[T])` on Python 3.12 and later. Check other uses
of the same `TypeVar` before you apply a fix.

## Return Self

```python
from typing import Self


class Session:
    def __enter__(self) -> Self:
        return self

    def reset(self) -> Self:
        return self
```

`PYI034` reports `__enter__`, and Smelt reports `reset`.

## Wait for a signal

```python
async with asyncio.timeout(1):
    await event.wait()
```

`ASYNC110` reports a polling loop even inside a timeout, which Smelt accepts.

## Keep optional imports lazy

```toml
[tool.ruff.lint]
extend-select = ["TID253"]

[tool.ruff.lint.flake8-tidy-imports]
banned-module-level-imports = ["sounddevice"]
```

`PLC0415` then accepts a local import of `sounddevice`. The ban applies to the whole
project, including an adapter that needs the import at module level.
