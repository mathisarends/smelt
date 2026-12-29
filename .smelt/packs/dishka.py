from smelt.rules import RulePack, forwarding_factory

pack = RulePack(
    "dishka",
    wiring_bases=("dishka.Provider",),
)

pack.require(
    "redundant-provider",
    forwarding_factory(
        base="dishka.Provider",
        decorator="dishka.provide",
        options=("scope", "cache", "provides", "override"),
        result_keyword="provides",
    ),
    imports=("dishka",),
    summary=(
        "A Dishka provider method only forwards typed dependencies to a constructor."
    ),
    rationale=(
        "A manual factory adds no behavior when Dishka would supply exactly the "
        "same dependencies. Smelt follows imports and re-exports to a project "
        "class with one explicit __init__. The provider must forward each typed "
        "parameter once in positional order or by matching keyword. Parameter "
        "types and generic arguments must resolve alike. Defaults, variadics, "
        "unresolved constructors, extra decorators, async or resource factories "
        "and transformations are skipped. Dishka also requests defaulted "
        "parameters when registering a class directly."
    ),
    bad=(
        "from dishka import Provider, Scope, provide\n"
        "\n"
        "class SqlAdminUserQuery:\n"
        "    def __init__(self, session: AsyncSession): ...\n"
        "\n"
        "class AdminProvider(Provider):\n"
        "    scope = Scope.REQUEST\n"
        "    @provide\n"
        "    def query(self, session: AsyncSession) -> AdminUserQuery:\n"
        "        return SqlAdminUserQuery(session)"
    ),
    good=(
        "from dishka import Provider, Scope, provide\n"
        "\n"
        "class AdminProvider(Provider):\n"
        "    scope = Scope.REQUEST\n"
        "    query = provide(SqlAdminUserQuery, provides=AdminUserQuery)"
    ),
    fix=(
        "Register the constructor directly. Keep the provider's scope, cache, "
        "provides and override settings and the imported decorator name."
    ),
    hint=(
        "Register a Dishka constructor directly instead of a provider method that "
        "only forwards its dependencies to it"
    ),
    smell=(
        "A Dishka provider method only forwards its typed dependencies to one "
        "constructor."
    ),
    no_smell=(
        "A factory without dependencies, such as one that reads settings, a "
        "factory with initialization logic, finalization or a resource lifecycle, "
        "or a constructor whose type hints do not supply the same inputs."
    ),
    repair=(
        "Register the constructor directly as suggested; verify its type hints and "
        "keep scope, cache and provides options."
    ),
    subject="{method} = {suggested_registration}",
)
