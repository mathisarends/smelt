# tests/unbounded-wait

A known test wait has no local deadline, or the scheduler clock is replaced.

- **Category:** tests
- **Activation:** policy — Enabled when rules.tests/unbounded-wait.polling_loops is true. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Bound every wait in tests with a timeout

## Why

A wedged subprocess or event wait can hang a suite. The rule reports subprocess calls without their own timeout, and awaited asyncio events, tasks, futures and processes without an enclosing wait_for or timeout context. A pytest.mark.timeout with a limit bounds every wait of the test but needs the pytest-timeout plugin, which is not checked. Smelt follows one call to a helper in the same file; deadlines set outside the test file are not seen, and tests.timeout_helpers lists your own guards. Replacing the clock of a running event loop is reported too, because deadlines on that clock can stop. Set polling_loops on the rule entry to true to also review while loops that only sleep until a state changes.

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

Use a timeout at the blocking process call or around the async wait. When replacing the scheduler clock, keep an independent real-time guard such as a parent-process timeout. For a polling loop, await a public completion signal within a deadline, or put the loop inside that deadline. Do not expose private state to get a signal.

## Config

- `rules`
- `rules.tests/unbounded-wait.polling_loops`
- `tests.timeout_helpers`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/unbounded-wait`.
