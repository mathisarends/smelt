# complexity/excess-private-definitions

A module contains more private definitions than the configured limit.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep private definitions per module within the limit; split cohesive groups out

## Why

A growing collection of private models and helpers can make a module's responsibility harder to understand. The rule counts the private classes, functions and type aliases directly in a production module body. Private constants are listed but never count, and methods and nested definitions are excluded. A larger cohesive model tree or parser may be intentional, because the count does not measure cohesion.

## Bad

```python
# With rules: {complexity/excess-private-definitions: {state: on, max: 2}}
class _Cookie: pass
class _StorageItem: pass
def _merge(existing, incoming): ...
class AuthenticationState: ...
```

## Good

```python
# A small local model stays beside its consumer.
class _Cookie: pass
class AuthenticationState: ...
```

## How to fix

Look for a cohesive group among the listed definitions that deserves its own module, and move its constants and validators with it. Do not make helpers public or extract arbitrary fragments merely to lower the count. Set max on the rule entry to change the limit of 12.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/excess-private-definitions`.
