# Project rules

Smelt reads static declarations without running project code. The module you
import from decides which check runs the rule.

| Import from | When the repair | Runs in |
| --- | --- | --- |
| `smelt.architecture` | moves code or changes a dependency | `smelt architecture check` |
| `smelt.style` | rewrites the code in place | `smelt style check` |

## First rule

Add `.smelt/architecture.py`. Use one module per file.

```python
from smelt.architecture import calls, forbid, identifiers, imports, require

BUSINESS_WORDS = ("portfolio", "ticker")

require(
    "feature-registration",
    calls.to("fastapi_canon.Feature").only_in_modules("app.features.*.feature"),
    hint="Register routers in the feature's feature.py.",
)
forbid(
    "stdlib-kernel",
    imports.from_package("app.kernel").to_package("pydantic"),
    hint="Use a dataclass.",
)
forbid(
    "business-name-in-kernel",
    identifiers.containing_words(*BUSINESS_WORDS).in_package("app.kernel"),
    hint="Move the concept to app.trading.",
)
```

Load the file in `smelt.yml` and enable each rule with the `project/` prefix.

```yaml
version: 6
project: {root_packages: [app]}
extensions: [.smelt/architecture.py]
rules:
  project/feature-registration: on
  project/stdlib-kernel: on
  project/business-name-in-kernel: on
```

## Selectors

| Selector | Module | Ends with |
| --- | --- | --- |
| `imports` | architecture | `to_package`, `to_layer`, `cross_feature`, `through` |
| `calls.to` | both | `only_in_modules` in architecture |
| `identifiers`, `modules`, `strings` | both | `containing_words` |
| `comments` | style | `containing_words` |
| `classes` | style | `named`, `name_ends_with`, `method(...).is_async()` |
| `instances.of` | style | `when_unique().named` |

Limit `imports` by caller with `from_package`, `not_from_package` and
`from_layer`, every other selector with `in_package`, `not_in_package` and
`in_layer`. In a package name, `*` stands for one whole segment, so
`from_package("app.features.*.application")` covers that package in every
feature. To check one workspace member, enable the rule in its `smelt.yml`.
Layers, libraries and required modules belong in
[the configuration](configuration.md).

## Load a rule pack

Add the library as `package:example-sdk` to `extensions` and enable its rules.
Run `smelt extensions sync`, commit `.smelt/extensions/*.json` and run
`smelt extensions check` in CI.

## Ship rules with a library

Write `.smelt/pack.py` at the library root. All its rules share one domain.

```python
from smelt.style import RulePack, instances

sdk = RulePack("example-sdk")
sdk.require(
    "runner-name",
    instances.of("example_sdk.Runner").when_unique().named("runner"),
    hint="Rename the only Runner in this module to runner.",
)
```

Run `smelt extensions build`, then `uv build`. Include
`example_sdk/smelt/example-sdk.json` in the wheel. Consumers load
`package:example-sdk` and enable `example-sdk/runner-name`.
