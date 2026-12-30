# Architecture as code

Declare layers, features and libraries in `smelt.yml`. Smelt checks every import
against them.

## A complete example

```yaml
architecture:
  features: app.features
  shared: [app.shared]
  composition_root: [app.main]
  wiring: ["app.features.*.infrastructure.di"]
  layers:
    domain: []
    application: [domain]
    infrastructure: [domain, application]
    presentation: [application, domain]
  layer_modules:
    infrastructure: [app.platform]
```

Everyone may import `shared`, which imports no feature. Nobody may import the
`composition_root`. Wiring modules may cross layers and features. Smelt does not check
the layers of a module without a role. Enable
[architecture/unclassified-module](rules/architecture/unclassified-module.md) to find
such modules.

## Layer placement and permissions

```yaml
architecture:
  layer_root: sdk
  layers:
    kernel: []
    contracts: [kernel]
    application: [contracts]
  layer_modules:
    contracts: [sdk.errors, sdk.models]
```

Smelt finds a layer by its package name: here `sdk.kernel`, with `features` also
`app.features.orders.domain` and `app.domain`. Each layer may import only the layers in
its own list, so `application` may not import `kernel`.

## Other paths inside a feature

```yaml
architecture:
  features: app.features
  layers:
    contracts: []
    presentation: [contracts]
  feature_paths:
    contracts: "."       # app/features/orders/__init__.py
    presentation: api    # app/features/orders/api/
```

Use this for a layer whose path differs from its name.

## Third-party libraries

```yaml
architecture:
  third_party:
    everywhere: [pydantic]
    infrastructure: [httpx, sqlalchemy]
    presentation: any
    app.features.auth.infrastructure.jwt: [jwt]
    app.features.*.feature: [fastapi_canon.Feature]
```

A layer may import only what is listed for it or for `everywhere`. Listing a
library for a module reserves it: other modules may import it only if their layer
lists it too.

## Feature dependencies

```yaml
architecture:
  cross_feature:
    dependencies:
      admin: [auth, users]
      auth: [users]
    exposes:
      auth: [presentation]
      users: [domain, presentation]
```

Features may not import each other by default. An import needs the dependency, an
exposed target layer and a permitted layer direction.

## Single layer pairs between features

```yaml
architecture:
  cross_feature:
    allow:
      orders.application: [catalog.domain, billing.domain]
```

Use either `allow` or the two lists above. The reverse direction needs its own entry.

## Indirect imports

```yaml
architecture:
  import_graph: {transitive: true}
```

Now `app.domain.model → app.shared.utils → sqlalchemy` is a finding too. A path
through a module that may import the library is fine.

## Keep optional extras out of startup

```yaml
architecture:
  optional_imports:
    default_entries: [app, app.cli]
    extras:
      audio: {imports: [sounddevice]}
      tests: {entries: [app.testing], imports: [pytest]}
```

Loading an entry module must not import the listed packages. A lazy `__getattr__`
export counts once an entry imports that name.

## Strict policy coverage

```yaml
project:
  exclude:
    "libs/client/src/client/generated/**": Generated SDK.
rules:
  architecture/uncovered-source: on
```

Every production file needs a role or an exclusion with a reason. An `ignore` entry
cannot hide these findings.
