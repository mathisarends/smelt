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
            "With architecture.layer_access: inherited, a layer may also import what the "
            "layers it lists may import. "
            "A library reached through a module whose layer may import it belongs to that "
            "layer; other paths still count. Indirect findings include a shortest import "
            "chain. Once architecture.third_party is set, a layer may import only the "
            "libraries listed under everywhere, the layer itself or the importing module. "
            "Set third_party to an empty mapping to require explicit permission for every library."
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
            "If the layer should use the library, list it, as in third_party: {api: [httpx]}. "
            "List it for one module to keep it out of the rest of the layer. "
            "`any` instead of a list opens a layer to every library no module reserves."
        ),
        canonical=(
            "Import only from layers this layer may depend on; reach other "
            "layers through a port wired in the composition root"
        ),
        config=(
            "architecture.layers.<layer>",
            "architecture.layer_access",
            "architecture.feature_paths.<layer>",
            "architecture.root_paths.<layer>",
            "architecture.layer_root",
            "architecture.layer_modules.<layer>",
            "architecture.third_party.<layer>",
            "architecture.third_party.everywhere",
            "architecture.import_graph.transitive",
            "architecture.import_graph.type_checking",
        ),
    )
