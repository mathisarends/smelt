from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class ForbiddenLayerDependency(Rule):
    activation = POLICIES["architecture/forbidden-layer-dependency"]
    name = "architecture/forbidden-layer-dependency"
    code = name
    architecture_scoped = True
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A layer imports a forbidden internal or third-party dependency.",
        rationale=(
            "Layers only stay replaceable and testable when dependencies point in one "
            "direction. An application service that imports infrastructure cannot be "
            "used without the database, HTTP client or framework behind it. With "
            "architecture.import_graph.transitive, the allowlist also applies to every "
            "reachable layer, including paths through allowed layers and helpers. "
            "For wiring, a third-party import made and allowed in a different layer "
            "belongs to that layer. Direct imports and imports through same-layer "
            "helpers still count. Indirect findings include a shortest import chain. A layer without "
            "third_party inherits architecture.default_third_party from its member, "
            "workspace root or base. Smelt Policy sets this default to deny."
        ),
        bad=(
            "# voice/application/session.py\n"
            "from gateway.features.voice.infra.sql import SqlVoiceSessionRepository"
        ),
        good=(
            "# voice/application/session.py\n"
            "from gateway.features.voice.application.ports import VoiceSessionRepository\n\n"
            "# gateway/bootstrap.py wires SqlVoiceSessionRepository to the port"
        ),
        fix=(
            "Depend on an abstraction (a port) owned by the importing layer or an allowed "
            "layer, and wire the concrete implementation in the composition root. "
            "For external packages, inspect the default with smelt policy show. "
            "An open outer layer can declare third_party: {api: allow}. A closed layer "
            "can grant specific packages with third_party: {api: {default: deny, allow: [httpx]}}."
        ),
        canonical=(
            "Import only from layers this layer may depend on; reach other "
            "layers through a port wired in the composition root"
        ),
        config=(
            "architecture.layers.<layer>",
            "architecture.features.layer_paths",
            "architecture.feature_paths.<layer>",
            "architecture.root_paths.<layer>",
            "architecture.layer_root",
            "architecture.layer_modules.<layer>",
            "architecture.third_party.<layer>",
            "architecture.default_third_party",
            "architecture.import_graph.transitive",
            "architecture.import_graph.type_checking",
        ),
    )
