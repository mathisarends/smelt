from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc


class AnonymousDictType(Rule):
    activation = POLICIES["modeling/anonymous-dict-return"]
    name = "modeling/anonymous-dict-return"
    code = name
    category = Category.MODELING
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A function returns an anonymous dictionary with fixed fields.",
        rationale=(
            "Fixed fields can be hard to discover and type-check when they only "
            "appear as string keys in a dictionary literal. This opt-in hint "
            "requires at least three distinct literal string keys by default, "
            "with no unpacking or computed keys. The function can return the literal "
            "directly or return a name assigned that literal in the same block. "
            "Only simple standalone calls with name arguments can intervene, "
            "such as save_user(user). A call on the dictionary itself stops the "
            "lookup. Called code may still mutate it. The rule checks unannotated functions "
            "and conventional dictionary or mapping return annotations with "
            "string keys. It skips named or quoted return and local types, dict "
            "comprehensions, dunder methods, common serializers including to_json and to_dict, "
            "and recognized override and overload decorators. A broad dict[str, Any] "
            "annotation alone is insufficient evidence of a fixed record. "
            "Use a package rule override for other serialization boundaries."
        ),
        bad="def totals() -> dict[str, int]:\n    return {'orders': 3, 'units': 4, 'cents': 1500}",
        good=(
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Totals:\n    orders: int\n    units: int\n    cents: int\n\n"
            "def totals() -> Totals:\n    return Totals(orders=3, units=4, cents=1500)"
        ),
        fix="Use a frozen dataclass for an internal value, a Pydantic model for validation or a TypedDict for a required dictionary interface. Preserve the serialized representation.",
        canonical="Name fixed-field records with a dataclass, a Pydantic model for validation or a TypedDict for mapping interfaces",
        config=("rules", "rules.modeling/anonymous-dict-return.min_keys", "overrides"),
        smell="Callers must know an undocumented set of field names to read the result.",
        no_smell="Keep genuine lookups or serialized output and document the reason for a local exception.",
        repair="Use a dataclass for an internal value or a Pydantic model for validation, preserving any required mapping interface.",
        subject="returned dictionary with {count} fields",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        minimum, _ = ctx.contracts.threshold(target.module, "anonymous_dict_min_keys")
        return f"Name returned records with {minimum} or more fixed keys using a dataclass, a Pydantic model for validation or a TypedDict for mapping interfaces"
