from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc


class AnonymousDictType(Rule):
    activation = POLICIES["TYP009"]
    code = "TYP009"
    name = "typing/anonymous-dict-type"
    category = Category.TYPING
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A function returns a dictionary literal that spells out a fixed record.",
        rationale=(
            "Fixed fields can be hard to discover and type-check when they only "
            "appear as string keys in a return expression. This opt-in hint "
            "requires at least three distinct literal string keys by default, "
            "with no unpacking or computed keys. It checks unannotated functions "
            "and conventional dictionary or mapping return annotations with "
            "string keys. It skips named or quoted return types, dict "
            "comprehensions, dunder methods, common serialization method names, "
            "and recognized override and overload decorators. A broad dict[str, Any] "
            "annotation alone is insufficient evidence of a fixed record. "
            "Use a package rule override for other serialization boundaries."
        ),
        bad="def totals() -> dict[str, int]:\n    return {'orders': 3, 'units': 4, 'cents': 1500}",
        good=(
            "from typing import TypedDict\n\n"
            "class Totals(TypedDict):\n    orders: int\n    units: int\n    cents: int\n\n"
            "def totals() -> Totals:\n    return {'orders': 3, 'units': 4, 'cents': 1500}"
        ),
        fix="Use a TypedDict for a record that stays a dictionary or a dataclass for a domain value. Preserve wire representations at serialization boundaries.",
        canonical="Name the fields of fixed-key dictionary records with a TypedDict or dataclass",
        config=("rules", "style.anonymous_dict_min_keys", "style.overrides"),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        minimum, _ = ctx.contracts.threshold(target.module, "anonymous_dict_min_keys")
        return f"Name returned dictionary records with {minimum} or more fixed keys using a TypedDict or dataclass"
