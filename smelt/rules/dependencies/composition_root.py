from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class CompositionRootLeak(Rule):
    activation = POLICIES["architecture/composition-root-leak"]
    name = "architecture/composition-root-leak"
    code = name
    architecture_scoped = True
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A module imports the composition root or a declared wiring module.",
        rationale=(
            "Wiring belongs in one place. When features reach for the container or the "
            "bootstrap module, construction logic spreads and dependencies become hidden. "
            "A root package can re-export names from its own composition root in a "
            "literal __all__ without using them itself. A named import or a "
            "qualified read through a stable package binding is checked at the "
            "consumer, even with transitive checks off. Callers of other exports do "
            "not inherit what the composition root imports. "
            "With wiring_scope: feature, exact composition modules can register "
            "marked wiring. Providers can wire their own feature while foreign "
            "imports still require explicit feature and layer grants. "
            "With architecture.import_graph.transitive, paths through arbitrary project "
            "modules are checked and reported with a shortest import chain."
        ),
        bad="# voice/application/session.py\nfrom gateway.main import container",
        good=(
            "# voice/application/session.py\n"
            "class StartSession:\n"
            "    def __init__(self, sessions: VoiceSessionRepository) -> None: ..."
        ),
        fix=(
            "Receive dependencies through constructor parameters and register them in the "
            "composition root."
        ),
        canonical=(
            "Receive dependencies as parameters; never import the composition"
            " root or wiring modules"
        ),
        config=(
            "architecture.composition_root",
            "architecture.wiring",
            "architecture.wiring_scope",
            "architecture.import_graph.transitive",
            "architecture.import_graph.type_checking",
        ),
    )
