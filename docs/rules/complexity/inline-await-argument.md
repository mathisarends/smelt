# complexity/inline-await-argument

An awaited result is passed directly to a call.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Name awaited results before passing them to a call

## Why

Naming the result makes the suspension point visible before the consuming call. Nested awaits such as `await f(await g())` count when the inner await is itself a direct argument. A plain `return await f()` is fine. Smelt checks direct positional and named keyword arguments in production code. It skips starred arguments, lambdas, comprehension bodies, conditional branches, boolean operators and while tests. Moving a value out of these contexts can change when or how often it is evaluated.

## Bad

```python
async def read(client):
    return Response(text=await client.read())
```

## Good

```python
async def read(client):
    text = await client.read()
    return Response(text=text)
```

## How to fix

Assign the awaited result to a local and keep the suspension behind its guards. Preserve the order of callable lookup and argument evaluation. Smelt suggests a keyword as a local name only when the module neither reads nor binds that name. There is no automatic rewrite.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/inline-await-argument`.
