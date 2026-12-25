from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class RedundantDishkaProvider(Rule):
    integration = Integration.DISHKA
    import_roots = frozenset({"dishka"})
    name = "dishka/redundant-provider"
    code = name
    category = Category.DISHKA
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A Dishka provider method only forwards typed dependencies to a constructor.",
        rationale="Dishka can register constructors directly using provide(Implementation, provides=Interface). This opt-in review recognizes direct, undecorated Provider subclasses and synchronous @provide methods containing only one return of a class-shaped constructor call. Every typed dependency must be forwarded once, with matching keyword names or unchanged positional order. Stable direct Dishka import aliases are supported. Methods without dependencies are excluded because they forward nothing: provide() requests every annotated constructor parameter from the container, even one with a default, so registering a settings class directly fails. Defaults, variadic signatures, extra decorators, mixins, async/generator/resource factories, transformations and unknown decorator options are excluded. Constructor annotations and dependency markers are not proven equivalent; the finding is a review candidate and never a graph validation or resource-ownership guarantee.",
        bad="from dishka import Provider, Scope, provide\n\nclass AdminProvider(Provider):\n    scope = Scope.REQUEST\n    @provide\n    def query(self, session: AsyncSession) -> AdminUserQuery:\n        return SqlAdminUserQuery(session)",
        good="from dishka import Provider, Scope, provide\n\nclass AdminProvider(Provider):\n    scope = Scope.REQUEST\n    query = provide(SqlAdminUserQuery, provides=AdminUserQuery)",
        fix="Review registering the constructor directly. Verify its type hints and Dishka dependency/component markers supply the same inputs; Dishka also requests parameters that have a default. Preserve class-level scope and explicit scope/cache/provides/override options. Keep factories with initialization logic or finalization. Suggested registrations use the canonical provide spelling; preserve the actual import alias when editing. No automatic rewrite is performed. Enable rules: {dishka/redundant-provider: hint}.",
        canonical=(
            "Register a Dishka constructor directly instead of a provider "
            "method that only forwards its dependencies to it"
        ),
        config=("rules", "overrides"),
        smell="A Dishka provider method only forwards its typed dependencies to one constructor.",
        no_smell="A factory without dependencies, such as one that reads settings, a factory with initialization logic, finalization or a resource lifecycle, or a constructor whose type hints do not supply the same inputs.",
        repair="Register the constructor directly as suggested; verify its type hints and keep scope, cache and provides options.",
        subject="{method} = {suggested_registration}",
    )
