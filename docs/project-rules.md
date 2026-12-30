# Project rules

Smelt reads static declarations without running project code.

## First rule

Add a file called `.smelt/rules/language.py`.

```python
from smelt.rules import comments, forbid

forbid(
    "project/comment-language",
    comments.containing_words("obviously", "simply", "just"),
    hint="Explain the constraint that makes the step necessary.",
)
```

List the file in the root `smelt.yml` and enable its rule.

```yaml
version: 5
project: {root_packages: [app]}
extensions: [.smelt/rules/*.py]
rules:
  project/comment-language: on
```

Run `smelt check --select project/comment-language`. The comment
`# Just retry the operation` produces one finding at the comment. The string
`"just"`, a docstring and the comment `# adjust the delay` pass. Words are
case-insensitive sequences of letters, digits and underscores.

## Load a rule pack

Choose the sources in the root `smelt.yml`. Keep existing local rule files
in the same list. Each project decides which rules to enforce.

```yaml
version: 5
project: {root_packages: [app]}
extensions:
  - package:smelt-cli/fastapi
  - package:smelt-cli/fastapi-canon
  - package:smelt-cli/dishka
rules:
  fastapi/missing-route-contract: on
  fastapi-canon/contract-in-router: on
  dishka/redundant-provider: on
```

Run `smelt extensions sync` and commit `.smelt/extensions/*.json` with
`smelt.yml`. Checks read these snapshots without importing the library.
Run `smelt extensions check` in CI with the dependencies installed. Sync
again after dependency updates and review the diff.

Packs can identify handlers and annotation wrappers even when individual
rules are off. See the [migration guide](upgrading.md#move-library-checks-to-project-rules).

## Ship rules with a library

Write the rules in `.smelt/pack.py` at the library root. For example, an
`example-sdk` distribution can require a short name for its only runner.

```python
from smelt.rules import RulePack, instances

sdk = RulePack("example-sdk")

sdk.require(
    "runner-name",
    instances.of("example_sdk.Runner").when_unique().named("runner"),
    hint="Rename the only Runner in this module to runner.",
)
```

Run these commands from the library root. No `smelt.yml` is needed.

```console
smelt extensions build
smelt extensions build --check
uv build
```

Include the generated `example_sdk/smelt/example-sdk.json` in the wheel.
Consumers list `package:example-sdk` under `extensions` and enable
`example-sdk/runner-name`. See the [selector examples](https://github.com/mathisarends/smelt/blob/5862462ed17a3f034fc2467f40c715e523d25c3b/docs/project-rules.md#names-calls-and-package-structure).
