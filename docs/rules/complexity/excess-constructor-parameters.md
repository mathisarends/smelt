# complexity/excess-constructor-parameters

An explicit constructor takes too many dependencies or unclassified parameters.

- **Category:** complexity
- **Activation:** explicit — Enable by rule setting or --select.
- **Automatic fix:** none; repair by hand
- **Guide:** Keep constructor dependencies and unclassified parameters within the limit

## Why

A long construction signature can expose several responsibilities or a group of values that travels together. Smelt counts positional and keyword-only parameters in explicit production __init__ methods, excluding the receiver, variadics and recognized plain values. Scalar builtins, UUIDs, dates and times, decimals, paths, fractions, literals and project enums are plain values, as are known containers and unions made up entirely of them. A service, Any, an unknown alias or a missing annotation still counts. This check can miss long lists of configuration flags. The positional limit remains independent. Generated constructors, recognized override and overload decorators, and classes with directly imported external bases are outside the check. Smelt cannot judge whether fields or collaborators should be grouped. The limit defaults to eight.

## Bad

```python
class Service:
    def __init__(self, *, store, cache, clock, log, metrics, auth, users, mail, queue): ...
```

## Good

```python
class Service:
    def __init__(self, *, store, runtime: RuntimeServices): ...
```

## How to fix

Look for cohesive groups of parameters or separable responsibilities. Tune the rule entry's max by package when legitimate constructors need a different limit.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain complexity/excess-constructor-parameters`.
