# dishka

Browse these rules with `smelt explain dishka`. The imports below control discovery in `smelt rules --unconfigured`. Checks run only when configured or explicitly selected.

| Rule | Reviewed files | Import (any) | Severity |
| --- | --- | --- | --- |
| [dishka/redundant-provider](redundant-provider.md) | source | `dishka` | hint |

## Enable one rule

```yaml
rules:
  dishka/redundant-provider: on
```

[All integrations](../README.md)
