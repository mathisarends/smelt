# Smelt

Enforce your project's Python conventions with `smelt.yml`.

```bash
uv tool install smelt-cli   # Python 3.12+
smelt init
smelt check
```

Review the layout that `smelt init` found. For example, in a `shop` package,
allow application code to import domain code and keep database adapters in
infrastructure.

```yaml
architecture:
  layer_root: shop
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
```

An import in the other direction produces a finding with a repair.

```text
src/shop/application/checkout.py:2:42  architecture/forbidden-layer-dependency
  application must not depend on infrastructure
    from shop.infrastructure.database import SqlOrderRepository
  Allowed: application → domain
  Repair: Move what application needs into a layer it may depend on (domain), or invert
          the dependency behind an abstraction.
```

Run `smelt check --changed` while editing and `smelt check --staged` before
committing. Run the full check in CI and after changing policy.

[Configuration](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/configuration.md) | [Rules](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/rules/README.md) ?
[Hooks and CI](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/integrations.md) | [All guides](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/README.md) ?
[Upgrading](https://github.com/mathisarends/smelt/blob/v0.41.0/docs/upgrading.md#upgrade-from-040-to-041) | [Changelog](https://github.com/mathisarends/smelt/blob/v0.41.0/CHANGELOG.md)
