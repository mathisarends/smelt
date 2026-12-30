from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class LoopInvariantCollection(Rule):
    name = "idioms/loop-invariant-collection"
    code = name
    category = Category.IDIOMS
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A membership lookup set is rebuilt in a loop from stable immutable inputs.",
        rationale=(
            "Building a lookup set again on every iteration can turn one "
            "validation pass into quadratic work and obscure a shared domain set. "
            "The rule reports a set comprehension on the right of in or not in "
            "when a for loop rebuilds it from a tuple that cannot change. The "
            "tuple must be a literal, annotated as tuple[T, ...] or a field of a "
            "frozen dataclass in the same module. Smelt stays quiet when the loop "
            "body contains anything it cannot prove harmless, such as an unknown "
            "call, a nested loop or an await. It relies on the annotations and "
            "does not prove immutability at run time. Tests are ignored."
        ),
        bad=(
            "def validate(wanted: tuple[str, ...], available: tuple[str, ...]):\n"
            "    for name in wanted:\n"
            "        if name not in {item for item in available}:\n"
            '            raise ValueError("Unknown name")'
        ),
        good=(
            "def validate(wanted: tuple[str, ...], available: tuple[str, ...]):\n"
            "    # Evaluate at the first required check if earlier evaluation matters.\n"
            "    names = set(available)\n"
            "    for name in wanted:\n"
            "        if name not in names:\n"
            '            raise ValueError("Unknown name")'
        ),
        fix=(
            "Build the lookup set once and reuse it. Moving the construction "
            "before a loop or guard can evaluate code that previously never ran; "
            "keep it lazy at the first check when that matters."
        ),
        canonical="Build a lookup set from stable inputs once, outside the loop",
        config=("rules", "overrides"),
    )
