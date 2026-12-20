from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class InlineDictLookup(Rule):
    name = "idioms/inline-dict-lookup"
    code = name
    category = Category.IDIOMS
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="An expression builds a dictionary of three or more entries and immediately reads it.",
        rationale=(
            "An inline translation table can hide a second decision inside a calculation, "
            "assignment or argument. This hint checks direct subscripts and get calls "
            "with one or two positional arguments. Keys must be literals or simple name "
            "references, including dotted attributes. Values may be dynamic. A complete "
            "return expression can already describe a named translation. Lookups embedded "
            "in that return are still checked. Named mappings, dictionary comprehensions, "
            "unpacking, computed keys, writes and deletes stay outside this rule."
        ),
        bad='threshold = int(amount) * {"": 1, "k": 1000, "m": 1000000}[scale]',
        good=(
            '_TIER_MULTIPLIERS = {"": 1, "k": 1_000, "m": 1_000_000}\n'
            "threshold = int(amount) * _TIER_MULTIPLIERS[scale]"
        ),
        fix=(
            "Name a static table. If entries depend on local state, extract a function "
            "or a local variable at the same evaluation point. Preserve KeyError or "
            "the original fallback. All entries and the get default are evaluated "
            "even on a hit. Switching to branches can change side effects."
        ),
        canonical="Name embedded lookup tables or extract a function that preserves evaluation order",
        config=("rules", "overrides"),
        smell="A larger expression hides a translation table.",
        no_smell="A function returns the lookup directly or reads a named table.",
        repair="Name the table or extract a helper while preserving eager evaluation and missing keys.",
    )
