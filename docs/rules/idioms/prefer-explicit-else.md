# idioms/prefer-explicit-else

A bare return separates two alternative actions at the end of a function.

- **Category:** idioms
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** warning
- **Automatic fix:** none; repair by hand
- **Guide:** Use an explicit else for the second of two final actions and remove the bare return
- **Smell:** A return hides the choice between two final calls.
- **No smell:** An empty guard returns before the function does any work.
- **Fix:** Use an explicit else for the second action and remove the bare return.

## Why

An explicit else shows that only one of the two calls runs. This rule checks the last two statements in each production function, including async and nested functions. The if must contain one call and a bare return, with no elif or else. The final statement must also be a call. Either call may be awaited. Empty guards, value returns, raising branches and choices inside loops or exception handlers are outside this convention.

## Bad

```python
async def send(chunk):
    if not connected():
        logger.warning('Offline')
        return
    await media.send(chunk)
```

## Good

```python
async def send(chunk):
    if not connected():
        logger.warning('Offline')
    else:
        await media.send(chunk)
```

## How to fix

Keep the condition and the first call. Remove the bare return and put the second call in an else branch. This also avoids Ruff RET505.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain idioms/prefer-explicit-else`.
