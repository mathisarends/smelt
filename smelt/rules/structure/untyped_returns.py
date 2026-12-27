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
            "requires narrowing, but neither type catches misspelled keys. This "
            "opt-in rule reports return annotations that hold a dictionary or "
            "mapping with string keys and values of Any or object, or a bare dict, "
            "anywhere in the type: in a list, a union, an iterator or a quoted "
            "annotation. A project alias such as type Payload = dict[str, Any] is "
            "followed to its definition. A standalone # smelt: open-mapping -- "
            "<reason> immediately above a module-level type or TypeAlias declaration "
            "marks just that mapping, including through re-exports and derived types. "
            "Value types include quoted annotations, unions, Optional and the "
            "first argument of Annotated. A list[Any] value is still a list. "
            "Smelt reports a missing reason, misplaced directive or redundant marker. "
            "Typed values such as dict[str, int], keys of another type, TypedDict "
            "and types from libraries stay quiet, and so do Callable signatures. "
            "Dunder methods, override and overload signatures and the serializers "
            "as_dict, asdict, dict, model_dump, to_dict and to_json are skipped. "
            "The same finding on a method-only project Protocol covers a class "
            "with every matching method signature. An incomplete match or a "
            "different signature still gets a separate finding. "
            "Parameters are outside scope. A function with at least one return "
            "that directly returns typing.get_type_hints, tomllib.load or "
            "tomllib.loads on every explicit return is exempt. The imports "
            "must be unshadowed. Generators, mixed returns, copies and modified "
            "results still get checked."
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
            "the boundary. Use dict[str, JsonValue] for JSON or explain who "
            "determines the keys on an open mapping alias."
        ),
        canonical="Return named records or explain an open mapping on its type alias",
        config=("rules", "overrides"),
        smell="Callers read string keys that no type checker compares with the producer.",
        no_smell="Use dict[str, JsonValue] for JSON or put # smelt: open-mapping -- <reason> above an explicit mapping alias.",
        repair="Name the fields in a dataclass, a Pydantic model or a TypedDict.",
    )
