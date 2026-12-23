# idioms/forbidden-broad-suppress

contextlib.suppress receives Exception or BaseException.

- **Category:** idioms
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** warning
- **Automatic fix:** none; repair by hand
- **Guide:** Suppress only named, expected exceptions, never Exception or BaseException
- **Smell:** Any error in the block disappears without a trace.
- **No smell:** The last cleanup step of a process, with the reason in an inline exception.
- **Fix:** Remove redundant suppress blocks or name the expected exceptions. Preserve caller cancellation.

## Why

It hides a misspelled attribute as well as the expected failure, and it leaves no trace. BaseException also hides KeyboardInterrupt and task cancellation. Ruff's BLE001 and S110 report the same mistake in an except handler but not in suppress, and SIM105 even suggests suppress as the replacement for a handler that passes. The rule resolves suppress, Exception and BaseException through module-level imports, also with an alias, and skips names that the module binds again. A broad class among narrow ones counts. A tuple of exceptions that is unpacked from a variable is not resolved, and tests are not checked.

## Bad

```python
import contextlib

async def close(client: Client) -> None:
    with contextlib.suppress(Exception):
        await client.close()
```

## Good

```python
import contextlib

async def close(client: Client) -> None:
    with contextlib.suppress(ConnectionError, TimeoutError):
        await client.close()
```

## How to fix

Remove suppress if the block cannot raise. Otherwise name the expected exceptions. If the layer cannot import a library error, translate it to a project error in the adapter. When stopping an asyncio task, call task.cancel() then use results = await asyncio.gather(task, return_exceptions=True). Inspect results[0] for a cleanup failure and handle or log it. Cancellation of the waiting caller still propagates. Catching CancelledError and passing can swallow that cancellation, while except Exception does not catch asyncio.CancelledError. For ordinary cleanup that must continue after an error, catch Exception and log it with logger.exception. Never suppress BaseException. Enable rules: {idioms/forbidden-broad-suppress: warning}, or select idioms/forbidden-broad-suppress.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain idioms/forbidden-broad-suppress`.
