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
            "them. Any allows unchecked operations. The value type object requires "
            "narrowing, but neither type names the keys. This opt-in rule reads "
            "the fields of dataclasses, attrs "
            "classes, Pydantic models, NamedTuple, TypedDict and msgspec.Struct, "
            "also where a class gets them through project base classes. It reports "
            "the same types as typing/untyped-dict-return: a dictionary or mapping "
            "with string keys and values of Any or object, or a bare dict, anywhere "
            "in the annotation and behind a project alias. ClassVar and InitVar, "
            "private attributes of Pydantic models and dunder names stay quiet, and "
            "so do the attributes of other classes, which are internal state. "
            "Value types include quoted annotations, unions, Optional and the "
            "first argument of Annotated. A list[Any] value is still a list. "
            "Arguments of a tool call, JSON Schema, metadata and the payloads of an "
            "external API have keys that someone else decides. In such a field, "
            "dict[str, JsonValue] states that the content is JSON and makes readers "
            "check a value before they use it. For arbitrary Python values, put "
            "# smelt: open-mapping -- <reason> directly above the module-level "
            "type or TypeAlias declaration that defines the open mapping. "
            "Imports, re-exports and derived aliases carry that declaration. "
            "An unrelated mapping in the same field still gets checked."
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
            "producer already has. Where someone else decides the keys, use "
            "dict[str, JsonValue] from Pydantic or a JSON type of the project. "
            "Review stored data before a Pydantic model starts to validate a field "
            "it used to pass through. Explain an open mapping once on its alias. "
            "Remove the directive when the alias gains a precise value type."
        ),
        canonical="Name nested fields or explain an open mapping on its type alias",
        config=("rules", "overrides"),
        smell="The type of a nested dictionary leaves its field names unchecked.",
        no_smell="Use dict[str, JsonValue] for JSON or declare an open mapping with # smelt: open-mapping -- <reason> above its type alias.",
        repair="Name the content in a dataclass, a Pydantic model or a TypedDict.",
    )
