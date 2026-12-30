from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ForeignPackageReexport(Rule):
    name = "api/foreign-reexport"
    code = name
    category = Category.API
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A package initializer re-exports a name defined outside its package.",
        rationale=(
            "A package initializer is the public API of the code below it. "
            "Re-exporting a sibling's or parent's name gives it a second import "
            "path that the owning package does not control, so a move in the "
            "owner breaks callers through a module they never chose. The rule "
            "reports a from-import in a production __init__.py when the source is "
            "a project module outside the package and a static __all__ or a "
            "same-name alias exports the name. Composition roots and declared "
            "wiring modules are skipped because they assemble names they do not "
            "own. Star imports and dynamic export lists are not seen."
        ),
        bad=(
            "# app/assembly/__init__.py\n"
            "from ..rtc.router import router as rtc_router\n"
            "from ..tools import agent_server\n\n"
            '__all__ = ["agent_server", "rtc_router"]\n\n'
            "# app/server.py\n"
            "from .assembly import agent_server, rtc_router"
        ),
        good=(
            "# app/server.py\n"
            "from .rtc.router import router as rtc_router\n"
            "from .tools import agent_server"
        ),
        fix=(
            "Import the names from their owning package where they are used, or "
            "export them from a package that contains the defining module. When "
            "the module assembles the application, declare it as the composition "
            "root or a wiring module instead."
        ),
        canonical="Re-export only names defined inside the package",
        config=("rules", "architecture.composition_root", "architecture.wiring"),
        smell="A package initializer re-exports a name whose defining module lies outside that package.",
        no_smell="Unexported imports, composition roots, wiring modules, guarded or rebound imports and third-party sources are not reported.",
        repair="Import the names from their owning package where they are used, or export them from a package that contains the defining module.",
        subject="{names} from {owner}",
    )
