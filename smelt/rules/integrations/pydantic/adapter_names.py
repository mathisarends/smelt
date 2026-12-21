from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class TypeAdapterNamingConvention(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic"})
    name = "pydantic/type-adapter-naming-convention"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A module-level Pydantic TypeAdapter has a name that omits its role.",
        rationale=(
            "_HOLDINGS reads like a collection of holdings. The name "
            "_HOLDINGS_ADAPTER tells readers which object validates that collection. "
            "This opt-in rule accepts adapter or ADAPTER as the final underscore-separated "
            "word, including the name adapter itself. It checks direct assignments to a "
            "single name in the module body, including annotated assignments and "
            "TypeAdapter[T](...) calls. It recognizes imports from pydantic and "
            "pydantic.type_adapter, including aliases. It skips star imports, names bound "
            "more than once in the file, discard names, local variables, class attributes, "
            "factory results and tests."
        ),
        bad=(
            "from pydantic import TypeAdapter\n\n"
            "_HOLDINGS = TypeAdapter(tuple[Holding, ...])\n"
            "holdings = _HOLDINGS.validate_python(payload)"
        ),
        good=(
            "from pydantic import TypeAdapter\n\n"
            "_HOLDINGS_ADAPTER = TypeAdapter(tuple[Holding, ...])\n"
            "holdings = _HOLDINGS_ADAPTER.validate_python(payload)"
        ),
        fix=(
            "Append _ADAPTER to a constant or _adapter to a lowercase name. "
            "Choose a more specific name if that spelling is taken. Update references, "
            "imports and exports. Smelt leaves the rename to you because other projects "
            "may import the old name."
        ),
        canonical="End module-level Pydantic TypeAdapter names with _ADAPTER or _adapter",
        config=("rules", "overrides"),
        smell="The name of a TypeAdapter looks like the data it validates.",
        no_smell="A published adapter name may need to stay stable for existing callers.",
        repair="Name the adapter explicitly and update its callers.",
        subject="{name}",
    )
