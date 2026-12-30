# Package APIs

Declare what a package must contain and what others may import from it. Options for
code conventions are in [Source conventions](source-conventions.md).

## Required and public modules

```yaml
architecture:
  packages:
    feature-shape:
      match: app.features.*
      required: [application.api, domain]
      public: [application.api]
    toolkit:
      match: app.toolkit
      public: ["."]
```

Callers outside the package may import only `public` modules; `"."` is the package
itself. These limits also apply to tests, wiring and composition roots.

## Restrict entry points by consumer

```yaml
architecture:
  packages:
    accounts:
      match: app.features.accounts
      public: [".", application]
      public_by_consumer:
        app.features.reminders.**: ["."]
```

Reminders may import only the package itself. Other callers keep both entry points.

## Restrict names on a public entry point

```yaml
architecture:
  packages:
    auth:
      match: app.auth
      public: [api]
      symbols:
        api:
          app.orders.**: [current_user]
```

Orders may import only `current_user` from `app.auth.api`.

## Suggest a facade

```yaml
architecture:
  packages:
    browser-api:
      match: app.browser
      min_imports_to_bundle: 3
      min_importers_to_export: 3
      count_tests: true
```

The first limit counts the modules one caller imports from the package. The second
counts the callers of one name, by default without tests.

## Let tests reach the internals

```yaml
architecture:
  packages:
    facades:
      match: app.*
      public: ["."]
      test_access: mirrored
```

`tests/recording/test_timeline.py` may now import `app.recording.capture`. Other tests
and `conftest.py` stay outside callers.

## Names used outside the repository

```yaml
architecture:
  packages:
    testkit:
      match: app.testkit
      public_symbols:
        - names: [clock.fake_clock]
          reason: Other repositories use it in their tests.
```

Smelt then no longer suggests making the name private or deleting it.

## Re-exports

```yaml
style:
  reexports: all    # or alias: from .models import Event as Event
  third_party_reexports: [fastapi, pydantic]
rules:
  api/prefer-facade-import: on
```

`from fastapi.routing import APIRouter` becomes `from fastapi import APIRouter`. Smelt
skips a library that is not installed in its own environment, so run `uv run smelt`.
