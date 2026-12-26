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
| Two nested conditions with two terms each | `SIM102` asks to combine them | [Three terms per condition](rules/complexity/excess-boolean-terms.md) | Handle the first failure with a guard. |
| Long conditional call argument | The formatter can split it over several lines | [Inline argument](rules/complexity/inline-call-argument.md) checks the source as written | Name the value if it can be computed at that point. |
| Conditional mapping in a loop | `PERF401` suggests a comprehension | [Comprehension steps](rules/complexity/excess-comprehension-steps.md) flags a nontrivial conditional element | Extract the per-item decision if it has a clear name. |
| `class Box(Generic[T])` | `UP046` reports the explicit base | [Inline type parameters](rules/typing/prefer-inline-type-parameters.md) can report the same class | Review one migration and check both tools again. |
| Methods returning their receiver | `PYI034` covers methods such as `__enter__` | [Self returns](rules/typing/prefer-self-return.md) skips those methods and covers ordinary methods such as `reset` | Check the actual return paths and subclass overrides. |
| Polling inside a timeout | `ASYNC110` can still report the loop | [Unbounded waits](rules/tests/unbounded-wait.md) accepts a recognized deadline | Prefer a completion signal with a timeout when one exists. |
| An SDK used only by an optional operation | `PLC0415` reports a local import | [Local imports](rules/architecture/forbidden-local-import.md) recognizes the declared extra and its eager adapters | Let one checker own local imports on each file. |

## Keep evaluation order

Given `if order.active and order.paid:` followed by a nested
`if stock.ready and stock.available:`, combining the two gives four terms.
When the function has no work left for an inactive or unpaid order,
return before reading stock.

```python
def reserve(order, stock):
    if not order.active or not order.paid:
        return
    if stock.ready and stock.available:
        stock.reserve(order)
```

If later work must run for every order, returning early would skip it.
Keep the first decision in `eligible = order.active and order.paid`,
then use `if eligible and stock.ready and stock.available:`. This keeps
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

Smelt Policy checks both sides of an optional import. Declare the extra once.
Here, CLI startup must work without Matplotlib.

```yaml
architecture:
  optional_imports:
    default_entries: [app.cli]
    extras:
      plot: {imports: [matplotlib]}
```

```python
# app/chart.py
from matplotlib import pyplot


def draw():
    pyplot.show()


# app/cli.py
def chart():
    from .chart import draw

    draw()
```

[Eager optional imports](rules/architecture/eager-optional-import.md)
reports moving `from .chart import draw` to module scope. The local import
rule allows the function to load that adapter and still reports an ordinary
local `import os`. A module-level class body runs at import time. Test startup
without the extra installed.

### Moving an existing project

1. Run `smelt check --select architecture/forbidden-local-import`. Check
   the source roots, test helpers and exclusions. Compare them with
   `ruff check --no-fix --no-fix-only --ignore-noqa --select PLC0415`. Ruff's file exceptions
   and `TID253` settings do not automatically carry over to Smelt.
2. Keep Ruff's check on files only Ruff analyzes. For files both tools
   cover, remove `PLC0415` from explicit Ruff selections. If you select
   `PL`, add `PLC0415` to the corresponding `ignore` or per-file list.
   Retire a duplicate `TID253` list only if it served solely to allow the
   local imports. Keep independent bans on module-level imports.
3. Move ordinary imports to module scope when initialization order permits.
   Delete `# noqa: PLC0415` for explained extras. For another necessary
   delay, move its reason to Smelt before letting Ruff clean up. One example
   is an expensive import that would slow down CLI help.

   ```python
   def render():
       # smelt: ignore-next[architecture/forbidden-local-import] -- keep CLI help fast
       from .renderer import render_page

       return render_page()
   ```

4. With `RUF100` enabled, preview `ruff check --fixable RUF100 --diff`.
   Keep the reason for any codes left on a line. Check formatting after
   moving comments, then run both tools again.

## Use one function complexity limit

This repository keeps Ruff `C901` at 10 and leaves out `PLR0911`, `PLR0912`
and `PLR0915`. They count returns, branches and statements respectively.
They often describe the same function, but a long straight-line function
or a set of early returns can exceed only one of those limits. Inspect
those cases before choosing the same trade-off for your project.

For a project covering the same files with both tools and selecting all
of `PL`, merge the following into the existing Ruff settings. Keep all
unrelated selections and ignores. Smelt never writes these settings.

```toml
[tool.ruff.lint]
extend-select = ["C901"]
ignore = ["PLC0415", "PLR0911", "PLR0912", "PLR0915"]

[tool.ruff.lint.mccabe]
max-complexity = 10
```
