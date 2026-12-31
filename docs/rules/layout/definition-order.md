# layout/definition-order

Definitions are out of public-first order within modeled execution boundaries.

- **Category:** layout
- **Activation:** explicit — Enable with rules: {layout/definition-order: on}.
- **Automatic fix:** some findings carry a fix
- **Guide:** Put public definitions before private ones, in the configured section order

## Why

Public interfaces should be easy to find. The rule compares the order of definitions with the configured sections, public before private. Dependencies take precedence: a definition that another one reads at definition time, for example in a decorator or a default, stays before it. Smelt pins statements whose execution it cannot model, and pinned definitions are listed under coverage.ordering[].barriers with check --format json --show-coverage. With constants_first: true in rules.layout/definition-order, uppercase constants bound once to a literal come first.

## Bad

```python
def _load():
    return 1

def get():
    return _load()
```

## Good

```python
def get():
    return _load()

def _load():
    return 1
```

## How to fix

Move the definitions into the expected order. check --fix applies bounded moves where the package permits safe-only fixes. A refused section names the blocking expression in fix_blocker and fix_reason; review it by hand. Ordering never changes names or visibility.

## Config

- `rules`
- `rules.layout/definition-order`
- `overrides`
- `project.python_version`

Explain it in the terminal with `smelt explain layout/definition-order`.
