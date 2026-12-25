# dishka/redundant-provider

A Dishka provider method only forwards typed dependencies to a constructor.

- **Category:** dishka
- **Activation:** explicit — Enable by rule setting or --select.
- **Severity when active:** hint
- **Automatic fix:** none; repair by hand
- **Guide:** Register a Dishka constructor directly instead of a provider method that only forwards its dependencies to it
- **Smell:** A Dishka provider method only forwards its typed dependencies to one constructor.
- **No smell:** A factory without dependencies, such as one that reads settings, a factory with initialization logic, finalization or a resource lifecycle, or a constructor whose type hints do not supply the same inputs.
- **Fix:** Register the constructor directly as suggested; verify its type hints and keep scope, cache and provides options.

## Why

A manual factory adds no behavior when Dishka would supply exactly the same dependencies. Smelt follows imports and re-exports to a project class with one explicit __init__. The provider must forward each typed parameter once in positional order or by matching keyword. Parameter types and generic arguments must resolve alike. Defaults, variadics, unresolved constructors, extra decorators, async or resource factories and transformations are skipped. Dishka also requests defaulted parameters when registering a class directly.

## Bad

```python
from dishka import Provider, Scope, provide

class SqlAdminUserQuery:
    def __init__(self, session: AsyncSession): ...

class AdminProvider(Provider):
    scope = Scope.REQUEST
    @provide
    def query(self, session: AsyncSession) -> AdminUserQuery:
        return SqlAdminUserQuery(session)
```

## Good

```python
from dishka import Provider, Scope, provide

class AdminProvider(Provider):
    scope = Scope.REQUEST
    query = provide(SqlAdminUserQuery, provides=AdminUserQuery)
```

## How to fix

Register the constructor directly. Keep the provider's scope, cache, provides and override settings and the imported decorator name.

## Config

- `rules`
- `overrides`

Explain it in the terminal with `smelt explain dishka/redundant-provider`.
