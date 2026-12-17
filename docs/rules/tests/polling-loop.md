# tests/polling-loop

A test loop sleeps until a state changes instead of waiting for the event.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** warning
- **Automatic fix:** none; repair by hand
- **Guide:** Wait for an event, future or queue, not for a state in a sleep loop
- **Smell:** The code under test can signal the state, through a callback, fake, task or queue, and the test asks for it repeatedly instead.
- **No smell:** A process, browser or server outside the test may offer no signal; keep such a loop bounded by a deadline and give its suppression that reason.
- **Fix:** Wait for the event itself, such as an asyncio.Event, a future or a queue the code signals.

## Why

A polling loop adds up to one interval to every run, and its attempts or timeout run out on a loaded machine. It also hides which event the test needs. The review recognizes time.sleep and awaited asyncio.sleep, anyio.sleep and trio.sleep, including import aliases, in a while loop whose condition reads a state, and in an endless while loop or a loop over range, itertools.count or itertools.repeat that a branch or a successful try leaves with break or return. It covers tests, fixtures, module-level functions such as a shared eventually(predicate), and nested functions the test itself runs. Loops with a fixed count or duration and no conditional exit, loops over data and loops that only yield with sleep(0) are not polling. Nested functions handed to the code under test and methods other than tests and setup functions can be fakes, so their loops are not reported; neither are tests that use trio's autojump_clock or mock_clock. Each loop is one finding.

## Bad

```python
async def test_worker_finishes():
    worker = Worker()
    worker.start()
    while not worker.done:
        await asyncio.sleep(0.01)
    assert worker.result == 3
```

## Good

```python
async def test_worker_finishes():
    finished = asyncio.Event()
    worker = Worker(on_finish=finished.set)
    worker.start()
    async with asyncio.timeout(1):
        await finished.wait()
    assert worker.result == 3
```

## How to fix

Wait for the event itself: an asyncio.Event or threading.Event that a fake or callback sets, a future, a queue, or the task under test. Keep a deadline around that wait. A shorter interval or more attempts is not a fix.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/polling-loop`.
