# complexity/inline-comprehension-argument

A list, set or dict comprehension is passed directly to a call.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Name list, set and dict comprehensions before passing them to a call

## Why

A local name separates the transformation from its use. Even a simple mapping accepted by `complexity/excess-comprehension-steps` builds a collection. Direct generators, chained comparisons and assert messages are skipped. Smelt checks direct positional and named keyword arguments in production code. It skips starred arguments, lambdas, comprehension bodies, conditional branches, boolean operators and while tests. Moving a value out of these contexts can change when or how often it is evaluated.

## Bad

```python
return Response(users=[to_user(row) for row in rows])
```

## Good

```python
users = [to_user(row) for row in rows]
return Response(users=users)
```

## How to fix

Assign the collection to a local and pass its name. Preserve the order of callable lookup and argument evaluation. Smelt suggests a keyword as a local name only when the module neither reads nor binds that name. There is no automatic rewrite.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/inline-comprehension-argument`.
