# Configuration

`smelt.yml` in the project root is the style guide. `smelt init` drafts it from the
existing code.

## A small Python project

```yaml
version: 5

project:
  root_packages: [shop]
  source_roots: [src]
  test_roots: [tests]

rules:
  layout/definition-order: on
  tests/unbounded-wait: on
```

Use `source_roots: ["."]` if the package is not under `src/`.
[Rule activation](rule-selection.md) explains `rules`.

## Rule parameters

```yaml
rules:
  complexity/excess-positional-parameters: {max: 3}
  modeling/anonymous-dict-return: {state: on, min_keys: 4}
  tests/missing-skip-reason: {state: on, reason_pattern: 'PROJ-\d+'}
```

A parameter alone also enables its rule, unless a [base](inheritance.md) turned the
rule off.

## Conventions for one package

```yaml
style:
  reexports: all
overrides:
  - match: [shop.orders, shop.billing]
    style: {reexports: alias}
    rules:
      complexity/excess-positional-parameters: {max: 4}
```

Everything else still comes from the project. `match` takes a list only in this form,
not under a named entry such as `orders: {match: shop.orders}`.

## Skip files

```yaml
project:
  exclude:
    "src/shop/generated/**": Generated client.
```

Smelt already skips untracked files that a `.gitignore` in the repository covers.

## Forbid directories by name

```yaml
project:
  forbidden_directories: [examples]
```

Applies at any depth, also outside the source and test roots.

## See the resolved policy

```bash
smelt config show
smelt config show --sources
```

```yaml
rules:
  architecture/import-cycle: 'on'  # base: .smelt/base.yml
  modeling/forbidden-class-affix: 'on'  # policy: style.forbidden_class_affixes in smelt.yml
  tests/unbounded-wait: 'off'  # project: smelt.yml
```

The comment names the setting that decides the rule. The command does not read the
code, so run `smelt check` after a policy change.

## Editor completion, hover and validation

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/mathisarends/smelt/v0.41.0/docs/schema/smelt.schema.json
version: 5
```

`smelt init` writes this first line, and `smelt config migrate --write` updates the
version after an upgrade. VS Code needs the YAML extension from Red Hat; in PyCharm, map
the URL under JSON Schema Mappings.

```bash
smelt config schema > .smelt.schema.json
```

For offline use, point `$schema` to this file.

## More topics

- [Shared configuration](inheritance.md)
- [uv workspaces](workspaces.md)
- [Exceptions](exceptions.md)
- [Permitted documents and word budgets](documents.md)
- [Layers, features and libraries](architecture.md)
- [Project rules](project-rules.md) and [rule packs](rule-packs.md)
