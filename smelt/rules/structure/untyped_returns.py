from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class UntypedDictReturn(Rule):
    name = "typing/untyped-dict-return"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.FILES, Index.SYNTAX})
    doc = RuleDoc(
        summary="A function declares a dictionary without field types as its result.",
        rationale=(
            "dict[str, Any] switches the type checker off for everyone who reads "
            "the result: a misspelled key and a wrong value type both pass. This "
            "opt-in rule reports return annotations that hold a dictionary or "
            "mapping with string keys and values of Any or object, or a bare dict, "
            "anywhere in the type: in a list, a union, an iterator or a quoted "
            "annotation. A project alias such as type Payload = dict[str, Any] is "
            "followed to its definition, so a name does not hide the dictionary. "
            "Typed values such as dict[str, int], keys of another type, TypedDict "
            "and types from libraries stay quiet, and so do Callable signatures. "
            "Dunder methods, override and overload signatures and the serializers "
            "as_dict, asdict, dict, model_dump, to_dict and to_json are skipped. "
            "The same finding on a method-only project Protocol covers a class "
            "with every matching method signature. An incomplete match or a "
            "different signature still gets a separate finding. "
            "Parameters are not reported: a function that receives parsed JSON "
            "stands at a boundary, and once no function returns an untyped "
            "dictionary, only those boundaries remain. JSON, OpenAPI and other wire "
            "formats are dictionaries by nature, so enable the rule for the "
            "packages that should work with named records."
        ),
        bad=(
            "from typing import Any\n\n"
            "def screen(entry: Entry) -> dict[str, Any]:\n"
            "    return {'id': entry.id, 'title': entry.title}"
        ),
        good=(
            "from dataclasses import dataclass\n\n"
            "@dataclass(frozen=True, slots=True)\n"
            "class Screen:\n    id: str\n    title: str\n\n"
            "def screen(entry: Entry) -> Screen:\n"
            "    return Screen(id=entry.id, title=entry.title)"
        ),
        fix=(
            "Return a frozen dataclass for an internal value, a Pydantic model "
            "where the data needs validation or a TypedDict where callers need a "
            "mapping, and update the callers that read string keys. Serialize at "
            "the boundary. Enable the rule under rules or in the override of one "
            "package; turn it off with a reason where a package owns a wire format."
        ),
        canonical="Return named records instead of dict[str, Any]",
        config=("rules", "overrides"),
        smell="Callers read string keys that no type checker compares with the producer.",
        no_smell="Keep dictionaries that are the wire format, in a package where the rule is off.",
        repair="Name the fields in a dataclass, a Pydantic model or a TypedDict.",
    )
