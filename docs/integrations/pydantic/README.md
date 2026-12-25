# pydantic

Browse these rules with `smelt explain pydantic`. The imports below control discovery in `smelt rules --unconfigured`. Checks run only when configured or explicitly selected.

| Rule | Reviewed files | Import (any) |
| --- | --- | --- |
| [pydantic/forbidden-settings-default](forbidden-settings-default.md) | source | `pydantic`, `pydantic_settings` |
| [pydantic/mutable-field-in-frozen-model](mutable-field-in-frozen-model.md) | source | `pydantic`, `pydantic_settings` |
| [pydantic/prefer-copy-replace](prefer-copy-replace.md) | source | `pydantic` |
| [pydantic/prefer-model](prefer-model.md) | source | `pydantic` |
| [pydantic/prefer-secret-type](prefer-secret-type.md) | source | `pydantic`, `pydantic_settings` |
| [pydantic/prefer-settings](prefer-settings.md) | source | `pydantic_settings` |
| [pydantic/type-adapter-naming-convention](type-adapter-naming-convention.md) | source | `pydantic` |

## Enable one rule

```yaml
rules:
  pydantic/forbidden-settings-default: on
```

[All integrations](../README.md)
