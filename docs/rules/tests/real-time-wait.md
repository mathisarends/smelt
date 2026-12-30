# tests/real-time-wait

A test or fixture sleeps for a fixed time.

- **Category:** tests
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Wait for an event, future or queue, or inject a clock; do not sleep
- **Smell:** The sleep gives background work time to finish, or lets a real timeout expire.
- **No smell:** A suite against a real device, browser or recording may need time to pass; exempt its directory with one reasoned ignore entry instead of a suppression for each sleep.
- **Fix:** Wait for an event, future or queue the code signals, or inject a clock; a shorter sleep is not a fix.

## Why

A fixed sleep guesses how long the code needs. Too short, the test fails on a loaded machine; long enough, every run pays for it. The rule reports time.sleep and awaited asyncio, anyio and trio sleeps in tests, fixtures, setup functions and helpers in the same file. sleep(0) is allowed, and so are sleeps that simulate something slow inside a double or a background task. A polling loop that ends when a state changes is not reported, because it mostly waits for a browser, server or database that sends no signal.

## Bad

```python
async def test_publishes_the_order():
    bus = Bus()
    received = []
    bus.subscribe(received.append)
    await bus.publish('order-1')
    await asyncio.sleep(0.05)
    assert received == ['order-1']
```

## Good

```python
async def test_publishes_the_order():
    bus = Bus()
    received = asyncio.Queue()
    bus.subscribe(received.put_nowait)
    await bus.publish('order-1')
    async with asyncio.timeout(1):
        assert await received.get() == 'order-1'
```

## How to fix

Wait for an asyncio.Event, future, queue or task that the code signals, with a deadline around it. For code that waits by itself, inject a clock or a sleep function and advance it. A shorter sleep makes the test less reliable.

## Config

- `rules`
- `tests.quality_exclude`

Explain it in the terminal with `smelt explain tests/real-time-wait`.
