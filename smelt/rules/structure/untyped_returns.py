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
            "Any permits unchecked operations on values. The value type object "
            "requires narrowing, but neither type catches misspelled keys. The "
            "rule reports return annotations that hold a dictionary with string "
            "keys and values of Any or object, or a bare dict, anywhere in the "
            "type and behind a project alias. Serializers such as to_dict and "
            "model_dump, dunder methods and overrides are skipped, and typed "
            "values such as dict[str, int] stay quiet. A # smelt: open-mapping -- "
            "<reason> directly above a module-level type alias marks a mapping "
            "whose keys someone else decides."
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
            "the boundary."
        ),
        canonical="Return named records or explain an open mapping on its type alias",
        config=("rules", "overrides"),
        smell="Callers read string keys that no type checker compares with the producer.",
        no_smell="Use dict[str, JsonValue] for JSON or put # smelt: open-mapping -- <reason> above an explicit mapping alias.",
        repair="Name the fields in a dataclass, a Pydantic model or a TypedDict.",
    )
