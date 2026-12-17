from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class UntypedDictField(Rule):
    name = "typing/untyped-dict-field"
    code = name
    category = Category.TYPING
    default_severity = Severity.WARNING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A record declares a dictionary without field types as one of its fields.",
        rationale=(
            "A record names its fields so that readers and the type checker know "
            "them. A field of dict[str, Any] gives that up for everything below it, "
            "and it is where an untyped dictionary moves when no function may "
            "return one. This opt-in rule reads the fields of dataclasses, attrs "
            "classes, Pydantic models, NamedTuple, TypedDict and msgspec.Struct, "
            "also where a class gets them through project base classes. It reports "
            "the same types as typing/untyped-dict-return: a dictionary or mapping "
            "with string keys and values of Any or object, or a bare dict, anywhere "
            "in the annotation and behind a project alias. ClassVar and InitVar, "
            "private attributes of Pydantic models and dunder names stay quiet, and "
            "so do the attributes of other classes, which are internal state. "
            "Arguments of a tool call, JSON Schema, metadata and the payloads of an "
            "external API have keys that someone else decides. In such a field, "
            "dict[str, JsonValue] states that the content is JSON and makes readers "
            "check a value before they use it; it is not reported. Enable the rule "
            "for the packages that should work with named records."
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
            "it used to pass through. Enable the rule under rules or in the override "
            "of one package; turn it off with a reason where a package mirrors an "
            "external schema."
        ),
        canonical="Give nested data a record of its own instead of dict[str, Any]",
        config=("rules", "overrides"),
        smell="A typed record carries a part that no type checker looks into.",
        no_smell="Keep opaque JSON as dict[str, JsonValue], and external schemas in a package where the rule is off.",
        repair="Name the content in a dataclass, a Pydantic model or a TypedDict.",
    )
