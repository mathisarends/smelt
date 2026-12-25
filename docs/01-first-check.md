# Level 1: First check

Write the first entries of your style guide and act on what Smelt finds. The
example is a small shop:

```text
src/shop/{domain,application,infrastructure}/
tests/test_checkout.py
```

## Draft the guide

```bash
uv tool install smelt-cli
smelt init --schema-file
```

`init` infers layers from your layout. The `--schema-file` flag adds a local
editor schema. The relevant part of `smelt.yml` looks like this.

```yaml
version: 5

project:
  source_roots: [src]
  test_roots: [tests]

architecture:
  default_third_party: allow
  layers:
    domain: {root_path: domain, may_depend_on: []}
    application: {root_path: application, may_depend_on: [domain]}
    infrastructure: {root_path: infrastructure, may_depend_on: [domain, application]}
```

The layer declarations activate `architecture/forbidden-layer-dependency`.
An empty `may_depend_on` list keeps the domain independent of other layers.

## Add conventions

Set `tests.layout` to `mirror` to check where tests live, and
add a `rules` section with a preference for how the code handles falsy values:

```yaml
tests:
  layout: mirror

rules:
  idioms/fallback-on-falsy-value: on
```

Set a rule to `on` to enforce it or `off` to disable it. List available rules
with `smelt rules --unconfigured`. Try a family with `smelt check --select typing`.

## Read the findings

```bash
smelt check --format text
```

```text
src/shop/application/checkout.py:2:42  architecture/forbidden-layer-dependency
  application must not depend on infrastructure
  Allowed: application → domain

src/shop/application/checkout.py:10:12  idioms/fallback-on-falsy-value
  optional parameter 'limit' uses truthiness for its default
    return limit or 100

tests/test_checkout.py  tests/misplaced-test
  Expected: tests/application/test_checkout.py

✗ 3 findings · 7 modules
```

Every finding fails `smelt check`. The report names the rule, the location
and a repair. Use `--format text` to see the evidence above.
`smelt explain idioms/fallback-on-falsy-value --verbose` shows the reasoning and examples.

## Act on a finding

| Choice | How |
| --- | --- |
| Fix the code | Move the misplaced test or review the fallback fix with `smelt check --select idioms/fallback-on-falsy-value --fix --unsafe-fixes` |
| Keep a deliberate exception | `return limit or 100  # smelt: ignore[idioms/fallback-on-falsy-value] -- Zero means the default.` |
| Change the convention | Edit `smelt.yml`; the change shows up in review |

Never weaken a rule just to get a green check.

**Next:** [Level 2: Architecture boundaries](02-architecture-boundaries.md)
