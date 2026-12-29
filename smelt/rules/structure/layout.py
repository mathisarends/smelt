from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class UnknownLayer(Rule):
    enabled_by_default = True
    name = "architecture/unknown-layer"
    code = name
    architecture_scoped = True
    category = Category.ARCHITECTURE
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A feature contains a package or module outside the declared layers.",
        rationale=(
            "Code outside the layer grid is invisible to every layer rule: voice/models/ "
            "or voice/helpers.py can import anything and be imported by anything. A "
            "feature's __init__.py is fine, and not every feature needs every layer."
        ),
        bad=(
            "voice/\n  domain/\n  application/\n  models/      # not a layer\n"
            "  helpers.py   # in no layer"
        ),
        good="voice/\n  domain/\n    models.py\n  application/",
        fix=(
            "Move the code into a declared layer, or assign its package to the "
            "intended layer. Use layer_modules for packages outside features."
        ),
        canonical="Place feature code inside one of the declared layers",
        config=(
            "architecture.layers",
            "architecture.layer_modules.<layer>",
        ),
    )


class UnclassifiedModule(Rule):
    name = "architecture/unclassified-module"
    code = name
    architecture_scoped = True
    category = Category.ARCHITECTURE
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="A module maps to no feature, layer, shared set or composition root.",
        rationale=(
            "Unclassified modules are exempt from layer and feature boundary checks: a domain module "
            "may import them. Composition-root/wiring restrictions and configured cycle checks still apply. Central code such as a "
            "database or storage package can be assigned through layer_modules. "
            "Root packages with no classified module at all (libraries) are skipped."
        ),
        bad="gateway/\n  platform/db.py    # neither shared, a layer nor a feature",
        good="# smelt.yml\narchitecture:\n  layers: {infrastructure: []}\n  layer_modules: {infrastructure: [gateway.platform]}",
        fix=(
            "Assign the package under layer_modules, list it in "
            "architecture.shared or composition_root, or move it into a feature."
        ),
        canonical=(
            "Place every module in a feature, a layer, the shared set or the "
            "composition root"
        ),
        config=(
            "architecture.layer_modules.<layer>",
            "architecture.shared",
            "architecture.composition_root",
        ),
    )
