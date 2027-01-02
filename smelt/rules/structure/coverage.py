from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class IncompleteCoverage(Rule):
    scope = "project"
    name = "architecture/uncovered-source"
    code = name
    category = Category.ARCHITECTURE
    requires = frozenset({Index.FILES})
    doc = RuleDoc(
        summary="Strict coverage found source outside the package selection or the declared layers, or an exclusion without a reason.",
        rationale=(
            "A passing check is only useful when production code cannot silently "
            "escape its package selection or classification. Strict coverage "
            "inventories source roots and Python workspace members independently of "
            "project.root_packages. A module needs a role only where its "
            "architecture declares layers or features; each workspace member decides "
            "for itself. Pure package facades do not need their own layer."
        ),
        bad=(
            "# smelt.yml\nproject:\n  root_packages: [backend]\nrules:\n  architecture/uncovered-source: on\n"
            "# A new workspace library exists but is not selected or classified."
        ),
        good=(
            "# smelt.yml\nproject:\n  root_packages: [backend, client]\n"
            "  source_roots: [backend/src, libs/client/src]\n"
            "rules:\n  architecture/uncovered-source: on\n"
            "architecture:\n  layers:\n    infrastructure: []\n  layer_modules:\n    infrastructure: [client]"
        ),
        fix=(
            "Select missing production packages. Where layers or features are "
            "declared, move unclassified implementation into an existing layer. "
            "Deliberately excluded code needs project.exclude entries with path and "
            "reason. Coverage gaps cannot be hidden by inline ignores or a narrowed "
            "check."
        ),
        canonical=(
            "Keep new source in the selected packages and declared layers, or "
            "exclude it with a reason"
        ),
        config=(
            "project.root_packages",
            "project.source_roots",
            "project.exclude",
            "architecture.layer_modules.<layer>",
        ),
        example_language="yaml",
    )
