# tests/unbounded-wait

A known test wait has no local deadline, or the scheduler clock is replaced.

- **Category:** tests
- **Activation:** policy — Enabled when rules.tests/unbounded-wait.polling_loops is true. Enable by rule setting or --select to check the built-in default.
- **Severity when active:** warning
- **Automatic fix:** none; repair by hand
- **Guide:** Bound every wait in tests with a timeout

## Why

A wedged subprocess or known Event.wait can hang a suite. This opt-in review aid checks subprocess.run/call/check_call/check_output and typed Popen wait/communicate calls for their own timeout, and awaited asyncio Event/Task/Future or subprocess Process waits for enclosing wait_for or timeout contexts. Async processes come from awaited create_subprocess_exec/shell factories or explicit Process annotations, including known fixture returns. Each wait/communicate needs its own guard; an earlier bounded read or a preceding kill does not bound a later exit wait. Configured qualified timeout helpers can supply guards, also as a decorator of the test. A pytest.mark.timeout with a limit on the test, its class or in the module's pytestmark bounds every wait of the test, including a synchronous subprocess. The nearest mark wins, and timeout(0) or timeout(None) sets no deadline. The mark needs the pytest-timeout plugin, which is not checked. One direct call to an unambiguous, undecorated, non-generator same-file helper is followed, including nested helpers and async helpers explicitly awaited or passed to asyncio.run. Findings identify the operation inside that helper and its caller. An enclosing caller deadline can bound async waits but never a synchronous subprocess. Uncalled definitions, unexecuted coroutines, callbacks, imported helper bodies, further helper calls, fixture execution, marks inherited from a base class, runner deadlines configured outside the test file and general task flow remain outside inference. Replacing the time method on a known running asyncio loop is reported separately because deadlines on that same clock can stop too. Controlled domain clocks and a single sleep(0) yield are not prohibited. Set rules.tests/unbounded-wait.polling_loops to true to also review a while loop whose only statement is an awaited asyncio.sleep with a literal numeric delay, including zero, and whose condition reads a state: a name, attribute, item or length, alone, negated, compared or combined with and/or. A negated predicate with no arguments, such as while not ready() or while not event.is_set(), also qualifies. When the awaited work fails before it changes that state, such a loop never ends. Ordering against anything but a literal can be a deadline and stays quiet, as do other calls, unconditional loops, loops with another statement and variable delays.

## Bad

```python
def test_import():
    subprocess.run([sys.executable, '-c', 'import app'], check=True)
```

## Good

```python
def test_import():
    result = subprocess.run([sys.executable, '-c', 'import app'], capture_output=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr
```

## How to fix

Use a timeout at the blocking process boundary or around a known async wait. When replacing the scheduler clock, retain an independent real-time guard such as a parent-process timeout. For a polling loop, await a public completion signal within a deadline chosen for the test, or put the loop inside that deadline. Do not expose private state to get a signal. Preserve bounded polling at real external boundaries. Findings sharing the same helper operation and diagnosis form a shared_helper presentation group with one repair and every affected test call site. JSON retains individual findings and identities; grouping does not change suppression, debt, severity totals or changed/staged scope.

## Config

- `rules`
- `rules.tests/unbounded-wait.polling_loops`
- `tests.timeout_helpers`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/unbounded-wait`.
