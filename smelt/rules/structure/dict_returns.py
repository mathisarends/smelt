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
            "Fixed fields can be hard to discover and type-check when they only "
            "appear as string keys in a dictionary literal. Smelt "
            "requires at least three distinct literal string keys by default, "
            "with no unpacking or computed keys. The function can return the literal "
            "directly or return a name assigned that literal in the same block. "
            "Only simple standalone calls with name arguments can intervene, "
            "such as save_user(user). A call on the dictionary itself stops the "
            "lookup. Called code may still mutate it. The rule checks unannotated functions "
            "and conventional dictionary or mapping return annotations with "
            "string keys. It also checks project aliases of untyped mappings, "
            "including imported aliases marked with # smelt: open-mapping. "
            "The declaration describes the type and does not excuse a fixed "
            "literal. Named records such as TypedDict stay quiet, as do dict "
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
        fix="Use a frozen dataclass for an internal value or a Pydantic model for validation. For output from a validated model, return model.model_dump(include={...}) and check aliases and serialization. This also satisfies pydantic/prefer-model. Use TypedDict for a required mapping interface only where the policy accepts it.",
        canonical="Name fixed-field records with a dataclass or a model and serialize at the boundary",
        config=("rules", "rules.modeling/anonymous-dict-return.min_keys", "overrides"),
        smell="Callers must know an undocumented set of field names to read the result.",
        no_smell="Keep genuine lookups or serialized output and document the reason for a local exception.",
        repair="Use a dataclass for an internal value or a Pydantic model for validation, preserving any required mapping interface.",
        subject="returned dictionary with {count} fields",
    )
