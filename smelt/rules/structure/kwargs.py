from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class UnstructuredKwargs(Rule):
    code = "TYP011"
    name = "typing/unstructured-kwargs"
    category = Category.TYPING
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A function leaves both the names and values of keyword arguments open.",
        rationale=(
            "A caller cannot discover accepted fields or check their types from "
            "an unannotated ** parameter or one annotated with Any or object. "
            "This opt-in rule recognizes unshadowed imports and aliases. It skips "
            "concrete value types, Unpack and ParamSpec annotations, dunder methods, "
            "stub bodies and decorators other than classmethod and staticmethod. "
            "Simple wrappers that only forward the parameter with ** stay quiet. "
            "Nested definitions are reviewed separately."
        ),
        bad='def user_name(**fields: object):\n    return fields["name"]',
        good="def user_name(*, name: str) -> str:\n    return name",
        fix="Use explicit keyword-only parameters or a named options model. Use Unpack with a TypedDict for an existing keyword contract. Review callers before changing a public signature.",
        canonical="Declare keyword-only parameters or a typed options contract for accepted fields",
        config=("rules", "style.overrides"),
        smell="Callers must inspect the implementation to learn which keywords the function accepts.",
        no_smell="Document an externally required open callback signature with a reasoned local exception.",
        repair="Declare accepted fields in the signature or a named options contract.",
        subject="{function}(**{parameter})",
    )
