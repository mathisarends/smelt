# Rule packs

Load the rules that a library ships, or ship rules with your own library.

## Load a rule pack

```yaml
# smelt.yml
extensions:
  - package:smelt-cli/fastapi
  - package:smelt-cli/fastapi-canon
  - package:smelt-cli/dishka
rules:
  fastapi/missing-route-contract: on
```

```bash
smelt extensions sync
git add .smelt/extensions
```

`smelt check` reads only the committed copies. A pack enables none of its rules, but it
affects general rules at once: with the FastAPI pack, the limit for positional
parameters skips route handlers.

## Check the copies in CI

```bash
smelt extensions check
```

Fails if a copy is missing or differs from the installed library. Run it, and `sync`
after an upgrade, in an environment that has the library installed.

## Ship rules with a library

```python
# .smelt/pack.py
from smelt.rules import RulePack, instances

sdk = RulePack("example-sdk")

sdk.require(
    "runner-name",
    instances.of("example_sdk.Runner").when_unique().named("runner"),
    hint="Rename the only Runner in this module to runner.",
)
```

```bash
smelt extensions build
smelt extensions build --check
```

Writes `src/example_sdk/smelt/example-sdk.json`. Ship this file in the wheel, and run
`--check` in CI. The selectors are the same as for [project rules](project-rules.md).

## Use the published pack

```yaml
extensions: [package:example-sdk]
rules:
  example-sdk/runner-name: on
```

Write `package:other-distribution/example-sdk` if the distribution has another name.
