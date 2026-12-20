# idioms/inline-dict-lookup

An expression builds a dictionary of three or more entries and immediately reads it.

- **Category:** idioms
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Name embedded lookup tables or extract a function that preserves evaluation order
- **Smell:** A larger expression hides a translation table.
- **No smell:** A function returns the lookup directly or reads a named table.
- **Fix:** Name the table or extract a helper while preserving eager evaluation and missing keys.

## Why

An inline translation table can hide a second decision inside a calculation, assignment or argument. This hint checks direct subscripts and get calls with one or two positional arguments. Keys must be literals or simple name references, including dotted attributes. Values may be dynamic. A complete return expression can already describe a named translation. Lookups embedded in that return are still checked. Named mappings, dictionary comprehensions, unpacking, computed keys, writes and deletes stay outside this rule.

## Bad

```python
threshold = int(amount) * {"": 1, "k": 1000, "m": 1000000}[scale]
```

## Good

```python
_TIER_MULTIPLIERS = {"": 1, "k": 1_000, "m": 1_000_000}
threshold = int(amount) * _TIER_MULTIPLIERS[scale]
```

## How to fix

Name a static table. If entries depend on local state, extract a function or a local variable at the same evaluation point. Preserve KeyError or the original fallback. All entries and the get default are evaluated even on a hit. Switching to branches can change side effects.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain idioms/inline-dict-lookup`.
