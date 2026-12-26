# Using Smelt with Ruff

Run each tool with its own settings. For installation, see
[hooks and CI](integrations.md#github-actions). For projects that used the
bundled Ruff file, see [the migration steps](upgrading.md#run-ruff-separately).

## Where checks overlap

These examples use Python 3.12 syntax and [Smelt Policy](policy.md). They were
checked with Ruff 0.17.8. Use
`ruff check --show-settings path/to/file.py` to see which rules your project
selects. Check a source file and a test. Smelt 0.37's Ruff base left
`PERF401` and `PYI034` unselected and skipped `ASYNC110` in `test_*.py`
and `*_test.py` under `tests/`.

| Code | Ruff | Smelt | Decision |
| --- | --- | --- | --- |
| Two nested conditions with five terms in total | `SIM102` asks to combine them | [Four terms per condition](rules/complexity/excess-boolean-terms.md) | Handle the first failure with a guard. |
| Long conditional call argument | The formatter can split it over several lines | [Inline conditional argument](rules/complexity/inline-conditional-argument.md) checks the source as written | Name the value if it can be computed at that point. |
| Conditional mapping in a loop | `PERF401` suggests a comprehension | [Comprehension steps](rules/complexity/excess-comprehension-steps.md) flags a nontrivial conditional element | Extract the per-item decision if it has a clear name. |
| `class Box(Generic[T])` | `UP046` reports the explicit base | [Inline type parameters](rules/typing/prefer-inline-type-parameters.md) can report the same class | Review one migration and check both tools again. |
| Methods returning their receiver | `PYI034` covers methods such as `__enter__` | [Self returns](rules/typing/prefer-self-return.md) skips those methods and covers ordinary methods such as `reset` | Check the actual return paths and subclass overrides. |
| Polling inside a timeout | `ASYNC110` can still report the loop | [Unbounded waits](rules/tests/unbounded-wait.md) accepts a recognized deadline | Prefer a completion signal with a timeout when one exists. |
| An SDK used only by an optional operation | `PLC0415` reports a local import | [Eager optional imports](rules/architecture/eager-optional-import.md) protects configured entry points | Check which module actually needs the dependency. |

## Keep evaluation order

Given `if order.active and order.paid:` followed by a nested
`if stock.ready and stock.available:`, combining the two gives four terms
and satisfies both checks. Adding `stock.local` brings the total to five.
When the function has no work left for an inactive or unpaid order,
return before reading stock.

```python
def reserve(order, stock):
    if not order.active or not order.paid:
        return
    if stock.ready and stock.available and stock.local:
        stock.reserve(order)
```

If later work must run for every order, returning early would skip it.
Keep the first decision in `eligible = order.active and order.paid`,
then use `if eligible and stock.ready and stock.available and stock.local:`. This keeps
stock reads conditional.

Format before reviewing a long call. At 88 columns the following argument
can span several lines, even if the unformatted source passed Smelt.

```python
def send(schedule, notify):
    notify(
        retry_at=schedule.next_attempt_at
        if schedule.status == "waiting_for_another_attempt"
        else None
    )
```

Here the callable is a local parameter and there are no earlier arguments.
Bind the whole conditional so the attribute read stays conditional.

```python
def send(schedule, notify):
    retry_at = (
        schedule.next_attempt_at
        if schedule.status == "waiting_for_another_attempt"
        else None
    )
    notify(retry_at=retry_at)
```

In a call such as `get_client().send(open_batch(), retry_at=...)`, extracting
the last argument first would move it ahead of two other calls.
To allow both layouts, set `rules: {complexity/inline-conditional-argument: off}`.
The checks for awaited results, comprehensions and reductions stay active
under Smelt Policy.

## Keep the loop's contract

For `values.append(item.label() if item.ready else item.fallback())` in a
mapping loop, a direct comprehension puts the decision inside the element.
A per-item function keeps only the mapping in the comprehension.

```python
def names(items):
    return [_name_for(item) for item in items]


def _name_for(item):
    return item.label() if item.ready else item.fallback()
```

If an async loop appends to a caller's list as events arrive, keep the
partial results. Materializing the stream before extending the list loses
earlier events on failure or cancellation.

## Check the typing contract

For `UP046`, compare Ruff's target with Smelt's `project.python_version` or
the owning package's `requires-python`. A simple `class Box(Generic[T])` may
become `class Box[T]` on Python 3.12 and later. Check inferred variance,
bounds and any other uses of the same `TypeVar` before applying a fix.
Run the type checker after the change.

If `__enter__` and `reset` both return `self` and name the enclosing class
in their annotations, `PYI034` reports `__enter__` and Smelt reports `reset`.
A factory that always constructs the base class cannot promise `Self` to
subclasses.

## Check deadlines

For an `asyncio.Event`, replace `while not event.is_set(): await asyncio.sleep(0.01)`
with a bounded wait. Choose the deadline for the test.

```python
async with asyncio.timeout(1):
    await event.wait()
```

A system that offers no signal may still need a bounded loop. With
`polling_loops` enabled, Smelt recognizes a limited set of asyncio loops
and deadlines. Other async libraries can need their own checks.

## Keep optional imports lazy

For an optional SDK, first check whether an eager re-export brings it into
a protected entry point. If the SDK must always load lazily, Ruff can
enforce that decision too. Merge these keys into your existing tables.

```toml
[tool.ruff.lint]
extend-select = ["TID253"]

[tool.ruff.lint.flake8-tidy-imports]
banned-module-level-imports = ["sounddevice"]
```

With `TID253` active for that module, `PLC0415` accepts its local import.
A project-wide ban is too broad if an adapter can import the SDK at module
level and only the optional operation imports the adapter. Test startup
without the extra installed.
