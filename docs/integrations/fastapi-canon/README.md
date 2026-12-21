# fastapi-canon

Browse these rules with `smelt explain fastapi-canon`. The imports below control discovery in `smelt rules --unconfigured`. Checks run only when configured or explicitly selected.

| Rule | Reviewed files | Import (any) | Severity |
| --- | --- | --- | --- |
| [fastapi-canon/contract-in-router](contract-in-router.md) | source | `fastapi_canon` | warning |
| [fastapi-canon/prefer-empty-response](prefer-empty-response.md) | source | `fastapi_canon` | warning |
| [fastapi-canon/redundant-channel-name](redundant-channel-name.md) | source | `fastapi_canon` | warning |
| [fastapi-canon/redundant-server-name](redundant-server-name.md) | source | `fastapi_canon` | warning |

## Enable one rule

```yaml
rules:
  fastapi-canon/contract-in-router: on
```

[All integrations](../README.md)
