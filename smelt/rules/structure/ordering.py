from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PublicDefinitionsFirst(Rule):
    name = "layout/definition-order"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.ORDERING})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="Definitions are out of public-first order within modeled execution boundaries.",
        rationale=(
            "Public interfaces should be easy to find. The rule compares the "
            "order of definitions with the configured sections, public before "
            "private. Dependencies take precedence: a definition that another one "
            "reads at definition time, for example in a decorator or a default, "
            "stays before it. Smelt pins statements whose execution it cannot "
            "model, and pinned definitions are listed under "
            "coverage.ordering[].barriers with check --format json "
            "--show-coverage. With constants_first: true in rules.layout/definition-order, "
            "uppercase constants bound once to a literal come first."
        ),
        bad="def _load():\n    return 1\n\ndef get():\n    return _load()",
        good="def get():\n    return _load()\n\ndef _load():\n    return 1",
        fix=(
            "Move the definitions into the expected order. check --fix applies "
            "bounded moves where the package permits safe-only fixes. A refused "
            "section names the blocking expression in fix_blocker and fix_reason; "
            "review it by hand. Ordering never changes names or visibility."
        ),
        canonical=(
            "Put public definitions before private ones, in the configured "
            "section order"
        ),
        config=(
            "rules",
            "rules.layout/definition-order",
            "overrides",
            "project.python_version",
        ),
    )
