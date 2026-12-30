# Source conventions

Set code conventions under `style`. The [rule catalog](rules/README.md) explains each
rule with an example.

## Project-wide options and package overrides

```yaml
style:
  dataclass_options: [frozen, slots]
overrides:
  legacy:
    match: app.legacy
    style: {dataclass_options: []}
```

Setting an option also enables its rule. An override applies to a package and
everything below it, and the closest one wins.

## Limits

```yaml
rules:
  complexity/excess-positional-parameters: {max: 3}
overrides:
  legacy:
    match: app.legacy
    rules:
      complexity/excess-positional-parameters: {max: 6}
```

In an override, `max` alone changes the limit but does not enable the rule.

## Imports and headers

```yaml
project:
  python_version: "3.14"    # default: requires-python
style:
  imports: {style: relative, max_relative_level: 1}
  future_annotations: when-needed
  module_import_exemptions: [facades, composition_root, wiring]
```

`from .models import Order` is relative, a parent import stays absolute.

## Comments and docstrings

```yaml
style:
  comments: forbid
  module_docstrings: forbid
  docstrings: interfaces
  docstring_readers: [pydantic.BaseModel]
  attribute_docstring_readers: []
```

`interfaces` keeps docstrings on protocols and abstract classes. List what reads
docstrings at runtime. An inline `ignore` cannot excuse a comment, only an entry in
`smelt.yml` can.

## Names

```yaml
style:
  private_modules: forbid
  forbidden_names: [utils, helpers]
  forbidden_class_affixes: [Base, Impl]
  module_logger_name: logger
  file_naming: {yaml_extension: yml, compose_basename: compose}
```

`file_naming` also covers hidden folders such as `.github` and `smelt.yml` itself.

## Classes and errors

```yaml
style:
  errors: {base: app.errors.AppError, allow: [TypeError]}
  bases: {pydantic.BaseModel: app.models.InputModel}
  str_enum_values: explicit
  discriminator_name: type
  discriminator_position: first
  type_dispatch: {style: match, min_branches: 2}
```

`errors.allow` lists the builtin exceptions that code may still raise.

## Private names and SDK clients

```yaml
style:
  public_attribute_boundary: module
  private_attribute_boundary: package
  navigation:
    namespace_types: [cdpify.CdpClient]
    instance_factories: [framework.needs]
```

`navigation` permits calls such as `self.client.target.close()` on types that Smelt
cannot analyze.

## Definition order

```yaml
style:
  ordering: {constants_first: true}
rules:
  layout/definition-order: on
```

`ordering` alone does not enable the rule. `smelt check --fix` moves the definitions
unless you set `fix: off`.

## Open mappings

```python
# smelt: open-mapping -- Registered handlers declare their own parameters
type HandlerArguments = Mapping[str, object]
```

Permits a mapping without named fields for `typing/untyped-dict-return` and
`typing/untyped-dict-field`.
