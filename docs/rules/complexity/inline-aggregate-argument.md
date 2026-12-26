# complexity/inline-aggregate-argument

A call receives the result of a builtin reduction over a generator.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Name the result of a builtin reduction over a generator before passing it to a call

## Why

A name separates the calculation from the call that consumes its result. The first argument to an unshadowed builtin `all`, `any`, `max`, `min`, `sorted` or `sum` must be a synchronous generator expression. Passing a generator directly is fine. Reductions with unpacked arguments, chained comparisons and assert messages are skipped. Smelt checks direct positional and named keyword arguments in production code. It skips starred arguments, lambdas, comprehension bodies, conditional branches, boolean operators and while tests. Moving a value out of these contexts can change when or how often it is evaluated.

## Bad

```python
return Summary(total=sum(item.price for item in items))
```

## Good

```python
total = sum(item.price for item in items)
return Summary(total=total)
```

## How to fix

Bind the whole reduction before the call. Keep the generator lazy so that `any` and `all` can still short-circuit. Preserve the order of callable lookup and argument evaluation. Smelt suggests a keyword as a local name only when the module neither reads nor binds that name. There is no automatic rewrite.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/inline-aggregate-argument`.
