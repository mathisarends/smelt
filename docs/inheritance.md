# Shared configuration

Put conventions that several projects follow into a base file.
[Smelt Policy](policy.md) is a ready-made base.

## Extend a base

```yaml
# shared/base.yml
style:
  forbidden_names: [utils, helpers]
rules:
  tests/unbounded-wait: on
```

```yaml
# shop/smelt.yml
version: 5
extends: [../shared/base.yml, ../shared/team.yml]
project:
  root_packages: [shop]
  source_roots: [src]
rules:
  tests/unbounded-wait: off
```

Later files win over earlier ones, and the project wins over its bases. Mappings
merge, but a list replaces the inherited list.

A base is a local file, so copy it into each repository. Only the paths in `extends`
are relative to the file that contains them. Paths such as `source_roots` are relative
to the project, even if a base sets them.

## Adding to an inherited list

```yaml
extends: [../shared/base.yml]
style:
  forbidden_names: {extend: [manager]}
  forbidden_class_affixes: {extend: [Impl]}
docs:
  allow: {extend: [docs/quickstart.md]}
```

Works for lists that add checks, and for `docs.allow`. Write lists of exceptions, such
as `ignore`, in full.

## Find entries that a list drops

```bash
smelt config show
```

```text
# style.forbidden_class_affixes in smelt.yml drops Impl from .smelt/base.yml
# style.forbidden_names extends .smelt/base.yml with manager from smelt.yml
```

`smelt check` does not report dropped entries.

## Dormant rules

```yaml
# .smelt/base.yml
rules:
  modeling/prefer-domain-exception: on
```

```yaml
# smelt.yml
extends: [.smelt/base.yml]
style:
  errors: {base: shop.errors.ShopError}
```

A base can enable a rule that needs a setting from the project. Without
`style.errors`, the rule reports nothing. If the project itself enables the rule
without that setting, the configuration is invalid.
