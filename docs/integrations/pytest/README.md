# pytest

Browse these rules with `smelt explain pytest`. The imports below control discovery in `smelt rules --unconfigured`. Checks run only when configured or explicitly selected.

| Rule | Reviewed files | Import (any) | Severity |
| --- | --- | --- | --- |
| [tests/bundled-exception-cases](bundled-exception-cases.md) | test | `pytest` | hint |
| [tests/fixture-shadowing](fixture-shadowing.md) | test | `pytest`, `pytest_asyncio` | hint |
| [tests/missing-case-id](missing-case-id.md) | test | `pytest` | hint |
| [tests/parameter-dependent-branch](parameter-dependent-branch.md) | test | `pytest` | hint |
| [tests/redundant-parametrization](redundant-parametrization.md) | test | `pytest` | hint |

## Enable one rule

```yaml
rules:
  tests/bundled-exception-cases: on
```

[All integrations](../README.md)
