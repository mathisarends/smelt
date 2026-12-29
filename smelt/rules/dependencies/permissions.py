from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ForbiddenImporter(Rule):
    activation = POLICIES["architecture/forbidden-importer"]
    name = "architecture/forbidden-importer"
    code = name
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        summary="A module imports a dependency reserved for other direct importers.",
        rationale=(
            "A shared layer can contain an adapter and its clients. Only the adapter "
            "needs to know the SDK. Match a dependency and its descendants by whole "
            "dotted segments on direct production imports, including local imports "
            "and resolved literal loaders. In `only`, a module name is exact. A "
            "whole-segment `*` matches one segment, as in `app.features.*.feature`. "
            "A trailing `.**` includes the matched module and all its descendants. "
            "An empty list forbids all direct callers. A named policy can govern "
            "several dependencies listed under dependencies. All matching policies "
            "apply independently of other boundaries. With `indirect: allow`, layers "
            "that reach the dependency only through an allowed importer need no "
            "third-party grant."
        ),
        bad="# app/skills/other.py\nfrom yaml import safe_load",
        good="# app/skills/other.py\nfrom app.skills.files import read_document",
        fix=(
            "Route the operation through a permitted module, or move the "
            "dependency-specific code there. If every feature owns an adapter, "
            "list `app.features.*.adapter` in `only`. The `*` matches one segment. "
            "Append `.**` to include descendants."
        ),
        canonical="Import restricted dependencies directly only in their declared adapters",
        config=("architecture.importers", "architecture.import_graph.type_checking"),
        smell="A caller bypasses the module that owns the dependency.",
        no_smell="If ownership changed, update the list of allowed importers.",
        repair="Call a permitted adapter or move the integration there.",
        group_by=("dependency",),
        subject="{dependency}",
    )


class ForbiddenSymbolImport(Rule):
    activation = POLICIES["api/forbidden-symbol-import"]
    name = "api/forbidden-symbol-import"
    code = name
    category = Category.API
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        summary="A consumer imports a name outside its public entry point contract.",
        rationale="A facade can serve several consumers with different responsibilities. Restrict exact public entries to a set of exported names per consumer. Direct named production imports, including relative imports, are checked before local aliasing. The facade resolver follows unambiguous definitions and static re-exports. Module imports, star imports, dynamic attributes and unresolved or module-valued exports supply no symbol evidence. All other boundaries still apply.",
        bad="from app.auth.api import CookieSettings as Settings",
        good="from app.auth.api import current_user as principal",
        fix="Use an allowed name or ask the facade owner to expose the operation the consumer needs.",
        canonical="Use only the public names allowed for this consumer",
        config=(
            "architecture.packages.<name>.symbols",
            "architecture.packages.<name>.public",
            "architecture.import_graph.type_checking",
        ),
        smell="A consumer reaches beyond the subset of a facade it needs.",
        no_smell="When the responsibility belongs to this consumer, update its contract with the owner.",
        repair="Use an allowed operation or move the responsibility to the owning module.",
        group_by=("entry", "selector"),
        subject="{consumer} imports {symbol}",
    )
