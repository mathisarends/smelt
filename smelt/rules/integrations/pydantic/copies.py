from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.base import Integration, Rule, RuleDoc


class PreferCopyReplace(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic"})
    name = "pydantic/prefer-copy-replace"
    code = name
    category = Category.PYDANTIC
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="model_copy(update={...}) names the changed fields as strings in a dictionary.",
        rationale=(
            "A type checker sees only a dictionary, and Pydantic does not "
            "validate the update. A misspelled field or a value of the wrong type "
            "goes unnoticed. From Python 3.13 on, copy.replace(model, "
            "field=value) makes the same copy, and ty and mypy compare the "
            "keywords with the fields of the model. The rule reports "
            "x.model_copy(update={...}) when the dictionary is written in the "
            "call with string keys that can be keywords and the declared Python "
            "minimum is 3.13 or newer. A copy that a method returns as Self, or "
            "that must keep a type variable, stays quiet because copy.replace "
            "widens the type. The rule recognizes the method by its name and does "
            "not check that the object is a Pydantic model."
        ),
        bad=(
            "def rename(order: Order, title: str) -> Order:\n"
            '    return order.model_copy(update={"title": title})'
        ),
        good=(
            "import copy\n\n"
            "def rename(order: Order, title: str) -> Order:\n"
            "    return copy.replace(order, title=title)"
        ),
        fix=(
            "Call copy.replace with the model and the changed fields as keywords. "
            "This needs Pydantic 2.10 or newer. The new values are still not "
            "validated at run time; build a new model when they come from "
            "outside. check --fix --unsafe-fixes rewrites the call and adds the "
            "import."
        ),
        canonical=(
            "Copy Pydantic models with copy.replace(model, field=value) except "
            "when the copy must preserve Self or a type variable"
        ),
        config=("rules", "overrides", "project.python_version"),
        subject="{fields}",
    )
