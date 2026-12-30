from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class CrossFeatureImport(Rule):
    activation = POLICIES["architecture/cross-feature-import"]
    name = "architecture/cross-feature-import"
    code = name
    architecture_scoped = True
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A feature imports another feature without permission.",
        rationale=(
            "Features are independent slices. Direct imports between them couple release "
            "cycles and make it impossible to reason about one feature in isolation. "
            "Declare the features each one uses in cross_feature.dependencies and the "
            "layers each one offers in cross_feature.exposes, or list exact layer pairs in "
            "cross_feature.allow. "
            "With architecture.import_graph.transitive, the policy also applies to all "
            "reachable feature modules, with a shortest import chain as evidence."
        ),
        bad="# billing/infra/charges.py\nfrom gateway.features.voice.infra.sql import CallLog",
        good=(
            "# billing/application/charges.py\n"
            "from gateway.features.voice.application.api import CallSummaryQuery"
        ),
        fix=(
            "Import a layer the other feature exposes, declare an intended relationship "
            "explicitly (`dependencies: {orders: [billing]}` with "
            "`exposes: {billing: [application]}`, or "
            "`allow: [{from: orders.application, to: billing.application}]`), move the "
            "shared concept into a `shared` package, or merge the features."
        ),
        canonical=(
            "Import another feature only through an allowed cross-feature relationship"
        ),
        config=(
            "architecture.cross_feature.default",
            "architecture.cross_feature.dependencies",
            "architecture.cross_feature.exposes",
            "architecture.cross_feature.allow",
            "architecture.import_graph.transitive",
            "architecture.import_graph.type_checking",
        ),
    )


class SharedImportsFeature(Rule):
    activation = POLICIES["architecture/shared-imports-feature"]
    name = "architecture/shared-imports-feature"
    code = name
    architecture_scoped = True
    category = Category.ARCHITECTURE
    requires = frozenset({Index.IMPORTS})
    doc = RuleDoc(
        before_edit=True,
        summary=("A shared or central module imports a feature module."),
        rationale=(
            "Shared code and central layers such as a platform package are importable by "
            "every feature. If they depend on a feature, every feature transitively "
            "depends on that feature and the slices collapse. With "
            "architecture.import_graph.transitive, paths through arbitrary project helpers "
            "and facades are checked and reported with a shortest import chain. The "
            "features root's initializer may re-export its features."
        ),
        bad="# gateway/shared/money.py\nfrom gateway.features.billing.domain import Currency",
        good="# gateway/shared/money.py\nclass Currency: ...",
        fix="Move the needed concept into shared, or move the shared code into the feature.",
        canonical="Keep shared and central modules independent of feature modules",
        config=(
            "architecture.features.root",
            "architecture.shared",
            "architecture.layer_modules.<layer>",
            "architecture.import_graph.transitive",
            "architecture.import_graph.type_checking",
        ),
    )
