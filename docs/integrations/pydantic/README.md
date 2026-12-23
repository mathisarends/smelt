# pydantic

Browse these rules with `smelt explain pydantic`. The imports below control discovery in `smelt rules --unconfigured`. Checks run only when configured or explicitly selected.

| Rule | Reviewed files | Import (any) | Severity |
| --- | --- | --- | --- |
| [pydantic/discriminator-name-convention](discriminator-name-convention.md) | source | `pydantic` | error |
| [pydantic/forbidden-settings-default](forbidden-settings-default.md) | source | `pydantic`, `pydantic_settings` | warning |
| [pydantic/mutable-field-in-frozen-model](mutable-field-in-frozen-model.md) | source | `pydantic`, `pydantic_settings` | hint |
| [pydantic/prefer-copy-replace](prefer-copy-replace.md) | source | `pydantic` | hint |
| [pydantic/prefer-model](prefer-model.md) | source | `pydantic` | hint |
| [pydantic/prefer-secret-type](prefer-secret-type.md) | source | `pydantic`, `pydantic_settings` | warning |
| [pydantic/prefer-settings](prefer-settings.md) | source | `pydantic_settings` | hint |
| [pydantic/type-adapter-naming-convention](type-adapter-naming-convention.md) | source | `pydantic` | warning |

## Enable one rule

```yaml
rules:
  pydantic/discriminator-name-convention: on
```

[All integrations](../README.md)
