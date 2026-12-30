# modeling/implicit-duration-unit

A numeric duration is named without its unit or written as an inline number.

- **Category:** modeling
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Put the unit in duration names (timeout_seconds) or use timedelta; avoid inline numbers

## Why

A constant called _FRAME_TIMEOUT = 2.0 does not say whether it means seconds or milliseconds, and asyncio.timeout(2.5) at two call sites drifts apart as soon as one of them is tuned. The rule reports numeric constants, class fields and parameters whose name ends in timeout, delay, interval, duration or wait. It also reports number literals passed as the duration of sleep, wait and timeout calls of time, asyncio, anyio and trio, or added to a clock reading. Names that end in a unit, timedelta values, sleep(0) and tests are not reported.

## Bad

```python
_FRAME_TIMEOUT = 2.0


async def settle(page):
    async with asyncio.timeout(2.5):
        await page.settle()
```

## Good

```python
_FRAME_TIMEOUT_SECONDS = 2.0
SETTLE_TIMEOUT_SECONDS = 2.5


async def settle(page):
    async with asyncio.timeout(SETTLE_TIMEOUT_SECONDS):
        await page.settle()
```

## How to fix

Append the unit to the name, e.g. _SECONDS or _ms, or type the value as datetime.timedelta. Move an inline duration into a constant or configuration field whose name states its purpose and unit, and reuse it at every call site that means the same wait.

## Config

- `rules`

Explain it in the terminal with `smelt explain modeling/implicit-duration-unit`.
