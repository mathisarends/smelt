# idioms/forbidden-broad-suppress

contextlib.suppress receives Exception or BaseException.

- **Category:** idioms
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Suppress only named, expected exceptions, never Exception or BaseException
- **Smell:** Any error in the block disappears without a trace.
- **No smell:** The last cleanup step of a process, with the reason in an inline exception.
- **Fix:** Remove redundant suppress blocks or name the expected exceptions. Preserve caller cancellation.

## Why

Suppressing Exception hides a misspelled attribute as well as the expected failure, and it leaves no trace. BaseException also hides KeyboardInterrupt and task cancellation. Ruff's BLE001 and S110 report the same mistake in an except handler but not in suppress. A broad class among narrow ones counts. A tuple of exceptions that is unpacked from a variable is not resolved, and tests are not checked.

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

Remove suppress if the block cannot raise. Otherwise name the expected exceptions. When stopping an asyncio task, call task.cancel(), then await asyncio.gather(task, return_exceptions=True) and check the result for a cleanup failure; cancellation of the waiting caller still propagates. For cleanup that must continue after an error, catch Exception and log it with logger.exception. Never suppress BaseException.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain idioms/forbidden-broad-suppress`.
