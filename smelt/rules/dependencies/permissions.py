from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ForbiddenImporter(Rule):
    activation = POLICIES["architecture/forbidden-importer"]
    name = "architecture/forbidden-importer"
    code = name
    architecture_scoped = True
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        summary="A module imports a library that is reserved for another module.",
        rationale=(
            "A layer can contain an adapter and its clients. Only the adapter needs to "
            "know the SDK. A library listed for a module in architecture.third_party is "
            "reserved: only that module, the modules below it and layers that list the "
            "library too may import it. This also holds for shared code and the "
            "composition root. The rule covers direct production imports, including local "
            "imports and resolved literal loaders. It matches a library and everything "
            "below it by whole dotted segments. If several entries match, the most "
            "specific library decides. Code that reaches the library only through its "
            "owner needs no permission."
        ),
        bad="# app/skills/other.py\nfrom yaml import safe_load",
        good="# app/skills/other.py\nfrom app.skills.files import read_document",
        fix=(
            "Call the module that owns the library, or move the code that needs the "
            "library there. If every feature owns an adapter, use a module such as "
            "`app.features.*.adapter` as the key. A `*` matches one segment."
        ),
        canonical="Import a reserved library only in the module that owns it",
        config=(
            "architecture.third_party.<module>",
            "architecture.import_graph.type_checking",
        ),
        smell="A caller bypasses the module that owns the library.",
        no_smell="If ownership changed, move the library to the new module's entry.",
        repair="Call the owning module or move the integration there.",
        group_by=("library",),
        subject="{library}",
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
