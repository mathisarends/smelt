from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class RepeatedNumericFactor(Rule):
    name = "complexity/repeated-numeric-factor"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="Several functions repeat a numeric factor in at least three calculations.",
        rationale=(
            "Readers have to reconstruct the meaning of an unnamed conversion factor "
            "at every use. This hint groups direct integer and finite float operands "
            "of *, / and // within one production module. It skips 0, 1, 2, booleans, "
            "named constants, annotations, defaults and lambdas. A connected tree of "
            "binary operators counts once per value, even in a chain like "
            "5 * 1024 * 1024. Separate call arguments count independently. "
            "At least two function or method bodies must participate, including "
            "async and nested definitions. The first literal anchors the finding. "
            "JSON evidence lists one location per calculation and stores the value "
            "as text to preserve large integers."
        ),
        bad=(
            "def memory_bytes(mib):\n"
            "    return mib * 1_048_576\n\n"
            "def limits(tmp, workspace):\n"
            "    return tmp * 1048576, workspace * 1_048_576"
        ),
        good=(
            "_BYTES_PER_MIB = 1_048_576\n\n"
            "def memory_bytes(mib):\n"
            "    return mib * _BYTES_PER_MIB\n\n"
            "def limits(tmp, workspace):\n"
            "    return memory_bytes(tmp), memory_bytes(workspace)"
        ),
        fix=(
            "Check whether the calculations share a meaning. If so, name the "
            "constant or extract a conversion helper. Preserve the units, bounds "
            "and rounding of each calculation. Equal numbers can be unrelated."
        ),
        canonical="Review numeric factors repeated in three calculations across multiple functions",
        config=("rules", "overrides"),
        smell="Several functions repeat the same unnamed arithmetic factor.",
        no_smell="A factor repeats within a single formula or a single function.",
        repair="Review the factor for a named constant or conversion helper.",
        subject="{value}",
    )
