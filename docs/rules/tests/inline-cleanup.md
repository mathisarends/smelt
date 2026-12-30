# tests/inline-cleanup

A test runs cleanup in the finally block of its own try statement.

- **Category:** tests
- **Activation:** policy — Enabled when rules.tests/inline-cleanup.repeated_cleanup selects review of repeated lifecycle code. Enable by rule setting or --select to check the built-in default.
- **Automatic fix:** none; repair by hand
- **Guide:** Clean up test resources in a yield fixture or a context manager
- **Smell:** The test body carries resource cleanup that hides the scenario and repeats across tests.
- **No smell:** Keep cleanup that belongs to the scenario of this one test; suppress it with that reason.
- **Fix:** Move the setup and the cleanup into a yield fixture or a context manager.

## Why

A try/finally in a test body mixes resource lifecycle with the scenario and can repeat the same cleanup across tests. A yield fixture or a context manager states the lifecycle once. The rule reports each test whose own try statement has a finally block that does something, except when that block contains an assert. Cleanup that depends on the scenario of one test can be the clearest form, so the finding is a review. Set repeated_cleanup on the rule entry to {} to report only modules where at least three tests repeat the same cleanup, or set min_tests there.

## Bad

```python
def test_upload(tmp_path):
    server = start_server(tmp_path)
    try:
        assert upload(server.url).ok
    finally:
        server.stop()
```

## Good

```python
@pytest.fixture
def server(tmp_path):
    running = start_server(tmp_path)
    yield running
    running.stop()

def test_upload(server):
    assert upload(server.url).ok
```

## How to fix

Move the setup and the cleanup into a yield fixture when several tests share the resource, or into a context manager such as contextlib.closing. Use monkeypatch to restore attributes and environment variables. Suppress the finding with the reason where the cleanup belongs to one scenario only.

## Config

- `rules`
- `tests.quality_exclude`
- `rules.tests/inline-cleanup.repeated_cleanup.min_tests`

Explain it in the terminal with `smelt explain tests/inline-cleanup`.
