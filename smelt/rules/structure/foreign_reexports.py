from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ForeignPackageReexport(Rule):
    code = "VIS012"
    name = "visibility/foreign-package-reexport"
    category = Category.VISIBILITY
    default_severity = Severity.WARNING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A package initializer re-exports a name defined outside its package.",
        rationale=(
            "A package initializer is the public API of the code below it. Re-exporting "
            "a sibling's or parent's name gives it a second import path that the "
            "owning package does not control: callers couple to the forwarding "
            "package, and a move in the owner breaks them through a module they "
            "never chose. The opt-in rule checks "
            "unconditional relative and absolute from-imports in production "
            "__init__.py files whose source module is a project module outside the "
            "initializer's package. A name counts as a re-export when a static "
            "__all__ lists it or a same-name alias marks it; renamed imports count "
            "through __all__. Composition roots and declared wiring modules assemble "
            "names they do not own and are skipped, because "
            "architecture/composition-root-leak guards their importers. Guarded or "
            "rebound bindings, star imports, dynamic export lists and third-party "
            "sources are outside its inference."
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
            "Import the names from their owning package where they are used, or export "
            "them from a package that contains the defining module. When the module "
            "assembles the application, declare it as the composition root or a wiring "
            "module instead. Check published import paths and import cycles before "
            "removing a re-export."
        ),
        canonical="Re-export only names defined inside the package",
        config=("rules", "architecture.composition_root", "architecture.wiring"),
        smell="A package initializer re-exports a name whose defining module lies outside that package.",
        no_smell="Unexported imports, composition roots, wiring modules, guarded or rebound imports and third-party sources are not reported.",
        repair="Import the names from their owning package where they are used, or export them from a package that contains the defining module.",
        subject="{names} from {owner}",
    )
