# fastapi

Browse these rules with `smelt explain fastapi`. The imports below control discovery in `smelt rules --unconfigured`. Checks run only when configured or explicitly selected.

| Rule | Reviewed files | Import (any) | Severity |
| --- | --- | --- | --- |
| [fastapi/missing-route-contract](missing-route-contract.md) | source | `fastapi` | error |
| [fastapi/redundant-router-name](redundant-router-name.md) | source | `fastapi`, `fastapi_canon` | error |

## Enable one rule

```yaml
rules:
  fastapi/missing-route-contract: on
```

[All integrations](../README.md)
