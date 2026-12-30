from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class AnonymousDictType(Rule):
    activation = POLICIES["modeling/anonymous-dict-return"]
    name = "modeling/anonymous-dict-return"
    code = name
    category = Category.MODELING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A function returns an anonymous dictionary with fixed fields.",
        rationale=(
            "Fixed fields are hard to discover and type-check when they only "
            "appear as string keys in a dictionary literal. The rule reports a "
            "function that returns a literal with at least three distinct string "
            "keys, directly or through a name assigned in the same block. It "
            "checks functions without a return annotation or with a plain "
            "dictionary or mapping annotation. TypedDict results, dict "
            "comprehensions, unpacked or computed keys and common serializers "
            "such as to_dict and to_json stay quiet. A broad dict[str, Any] "
            "annotation alone is not enough evidence of a fixed record."
        ),
        bad="def totals() -> dict[str, int]:\n    return {'orders': 3, 'units': 4, 'cents': 1500}",
        good=(
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Totals:\n    orders: int\n    units: int\n    cents: int\n\n"
            "def totals() -> Totals:\n    return Totals(orders=3, units=4, cents=1500)"
        ),
        fix=(
            "Use a frozen dataclass for an internal value or a Pydantic model for "
            "validation. For output from a validated model, return "
            "model.model_dump(include={...}) and check aliases and serialization. "
            "Use TypedDict for a required mapping interface only where the policy "
            "accepts it."
        ),
        canonical="Name fixed-field records with a dataclass or a model and serialize at the boundary",
        config=("rules", "rules.modeling/anonymous-dict-return.min_keys", "overrides"),
        smell="Callers must know an undocumented set of field names to read the result.",
        no_smell="Keep genuine lookups or serialized output and document the reason for a local exception.",
        repair="Use a dataclass for an internal value or a Pydantic model for validation, preserving any required mapping interface.",
        subject="returned dictionary with {count} fields",
    )
