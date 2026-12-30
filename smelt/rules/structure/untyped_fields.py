from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class UntypedDictField(Rule):
    name = "typing/untyped-dict-field"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A record declares a dictionary without field types as one of its fields.",
        rationale=(
            "A record names its fields so that readers and the type checker know "
            "them. A dictionary with values of Any or object does not name its "
            "keys. The rule reports fields of dataclasses, attrs classes, "
            "Pydantic models, NamedTuple, TypedDict and msgspec.Struct that hold "
            "a dictionary with string keys and values of Any or object, or a bare "
            "dict, also behind a project alias. Attributes of other classes are "
            "internal state and stay quiet. When someone else decides the keys, "
            "dict[str, JsonValue] states that the content is JSON. For arbitrary "
            "Python values, put # smelt: open-mapping -- <reason> directly above "
            "the module-level type alias."
        ),
        bad=(
            "from dataclasses import dataclass\nfrom typing import Any\n\n"
            "@dataclass(frozen=True)\n"
            "class Customer:\n    name: str\n    address: dict[str, Any]"
        ),
        good=(
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True)\n"
            "class Address:\n    street: str\n    city: str\n\n"
            "@dataclass(frozen=True)\n"
            "class Customer:\n    name: str\n    address: Address"
        ),
        fix=(
            "Declare the content as a record of its own, or reuse the one its "
            "producer already has. Review stored data before a Pydantic model "
            "starts to validate a field it used to pass through. Remove the "
            "directive when the alias gains a precise value type."
        ),
        canonical="Name nested fields or explain an open mapping on its type alias",
        config=("rules", "overrides"),
        smell="The type of a nested dictionary leaves its field names unchecked.",
        no_smell="Use dict[str, JsonValue] for JSON or declare an open mapping with # smelt: open-mapping -- <reason> above its type alias.",
        repair="Name the content in a dataclass, a Pydantic model or a TypedDict.",
    )
