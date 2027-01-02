# Configure a project

Run `smelt init` beside `pyproject.toml`. The generated `smelt.yml` links to
the [schema](schema/smelt.schema.json) for editor completion.

```yaml
version: 6
project:
  source_roots: [src]
  root_packages: [billing]
  test_roots: [tests]

architecture:
  layer_root: billing
  layers:
    domain: []
    application: [domain]
    adapters: [domain, application]
  third_party:
    adapters: [httpx]

tests:
  layout: mirror

rules:
  architecture/import-cycle: on
  layout/forbidden-comment: on
  complexity/excess-positional-parameters: {max: 3}
```

## Layer placement and permissions

Each row lists the other layers it may import. Here `billing.application`
can use `billing.domain`. An import of `billing.adapters` from either layer
fails. Run `smelt check --strict-coverage` to find unclassified code.

## Keep a layer out of features

```yaml
architecture:
  features: billing.features
  layers:
    service: [events]
    events: []
  feature_paths: {events: null}
```

Without `null`, the central layer `events` also claims every file or
package named `events` inside a feature.

## Third-party libraries

With `third_party` set, layers need permission to import a library.
Only adapters can import `httpx` in this example. Use `everywhere` for
shared dependencies.

## Inherit permissions

```yaml
architecture:
  layer_root: billing
  layer_access: inherited
  layers:
    domain: []
    application: [domain]
    adapters: [application]
```

`adapters` may import `domain` through `application`. The default `exact`
is stricter and permits only listed layers. Libraries are never inherited.

## Restrict entry points by consumer

In [billing.yml](billing.yml), `public: ["."]` exposes the domain package
through its facade. `public_by_consumer` restricts callers:

```yaml
architecture:
  packages:
    - match: billing.plugins.*
      public: [".", hooks]
      public_by_consumer:
        billing.application: ["."]
        billing.adapters: []
```

A name covers the package and its submodules; `[]` forbids imports.

## Test layout

`layout: mirror` puts tests for `src/billing/domain/orders.py` in
`tests/domain/test_orders.py`. It checks [existing tests](rules/tests/misplaced-test.md).

```yaml
tests:
  layout: mirror
  unmirrored: [tests/integration/**] # tests without a source module
```

## Shared settings

Adopt the [House Style](policy.md) with `extends: [.smelt/style.yml]`.
`smelt architecture init` [extracts boundaries](policy-settings.md).
Lists normally replace inherited values. Use `{extend: [item]}` to append
where supported. Review with `smelt config show --sources`.
In a uv workspace, run `smelt init --member packages/new` from the root
and run the full check there.

## Library API

```yaml
project:
  public_api:
    billing.testing: Other repositories build orders for their tests with it.
    billing.server.create_app: ASGI hosts build the app themselves.
```

Private names and submodules stay checked.

## Where an exception belongs

Use `overrides` for a package with different conventions, a
[reasoned ignore](adoption.md#silence-one-finding) for a specific finding,
and `project.exclude` for files outside the analysis.

## Documentation

```yaml
docs:
  allow: [README.md, "{member}/README.md", "docs/*.md"]
  markdown: ["**/README.md", "docs/*.md"]
  prose_budgets: {"**/*.md": 300}
rules:
  docs/missing-document-budget: on
```

`allow` limits Markdown files. `markdown` selects those requiring budgets.
The lowest matching limit applies. Code blocks are free.
In all three settings, `{member}/` starts a path at each included uv
member when `project.workspace: uv`. Elsewhere it matches nothing.
