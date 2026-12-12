from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ImplicitKeywordContract(Rule):
    name = "typing/implicit-keyword-contract"
    code = name
    category = Category.TYPING
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A definition or call site hides its keyword contract.",
        rationale=(
            "A caller cannot discover accepted fields or check their types from "
            "an unannotated ** parameter or one annotated with Any or object. "
            "This opt-in rule recognizes unshadowed imports and aliases. It skips "
            "concrete value types, Unpack and ParamSpec annotations, dunder methods, "
            "stub bodies and decorators other than classmethod and staticmethod. "
            "Simple wrappers that only forward the parameter with ** stay quiet. "
            "Nested definitions are reviewed separately. At a call site, a single-use dictionary with fixed identifier keys unpacked immediately into one call hides its keyword arguments. Reused mappings, dynamic keys and forwarding stay valid. Conditional dictionary construction is a separate rule."
        ),
        bad='def user_name(**fields: object):\n    return fields["name"]',
        good="def user_name(*, name: str) -> str:\n    return name",
        fix="Use explicit keyword-only parameters or a named options model. Use Unpack with a TypedDict for an existing keyword contract. At a call, spell out fixed keyword arguments and preserve evaluation order. Review callers before changing a public signature.",
        canonical="Declare accepted keywords explicitly and pass fixed arguments by name",
        config=("rules", "style.overrides"),
    )
