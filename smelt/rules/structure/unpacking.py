from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ConditionalDictUnpacking(Rule):
    name = "idioms/conditional-dict-unpacking"
    code = name
    category = Category.IDIOMS
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A dictionary unpacks a conditional expression with **.",
        rationale=(
            "Optional fields are easy to miss among conditional expansions. "
            "This opt-in rule reports a dictionary literal once, at its first "
            "conditional expansion, even when both branches supply fields. "
            "Ordinary merges, conditional values of named keys and call "
            "arguments are outside its scope."
        ),
        bad='payload = {"id": key, **({"age": age} if age is not None else {})}',
        good='payload = {"id": key}\nif age is not None:\n    payload["age"] = age',
        fix=(
            "Use explicit branches or a model serializer with the same omission "
            "semantics. Preserve evaluation order, duplicate key precedence and "
            "the distinction between missing, None and falsy values."
        ),
        canonical="Build optional dictionary fields explicitly or use a model serializer",
        config=("rules", "style.overrides"),
        smell="Readers have to reconstruct which fields exist from conditional ** expansions.",
        no_smell="Keep a required single expression with a reasoned local exception.",
        repair="Express optional fields explicitly and preserve key precedence and omission semantics.",
        subject="conditional expansions in one dictionary ({count})",
    )
