from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, Rule, RuleDoc


class PreferCopyReplace(Rule):
    integration = Integration.PYDANTIC
    import_roots = frozenset({"pydantic"})
    name = "pydantic/prefer-copy-replace"
    code = name
    category = Category.PYDANTIC
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="model_copy(update={...}) names the changed fields as strings in a dictionary.",
        rationale=(
            "A type checker sees only a dictionary, and Pydantic does not validate the "
            "update. A misspelled field or a value of the wrong type goes unnoticed. "
            "From Python 3.13 on, copy.replace(model, field=value) makes the same copy, "
            "and ty and mypy compare the keywords with the fields of the model. Pyright "
            "1.1.414 does not: it checks them only in model.__replace__(...). "
            "The rule reports x.model_copy(update={...}) when the dictionary is written "
            "in the call and every key is a string that can be a keyword. It needs a "
            "declared minimum of Python 3.13 or newer. Calls with deep, a computed key, "
            "** or a dictionary that is built elsewhere stay quiet, and so does "
            "super().model_copy(...). A copy that a method returns as Self also stays "
            "quiet: ty and mypy give copy.replace(self, ...) the type of the class and "
            "reject it as Self, so only a cast would help. pyright accepts it. This "
            "covers Self, Self | None and a copy of self inside another type such as "
            "tuple[Self, int]. The same widening can lose a type variable. In "
            "def change[T: A](item: T) -> T, keep item.model_copy so that a "
            "subclass stays the return type. This applies to copies of parameters "
            "annotated with a type variable that occurs in the return type, "
            "including constrained variables and module-level TypeVar declarations. "
            "Other copies in the function are still checked. Tests are not checked. "
            "The rule recognizes the method by its name and does not check that "
            "the object is a Pydantic model."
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
            "Call copy.replace with the model and the changed fields as keywords. This "
            "needs Pydantic 2.10 or newer. copy.replace calls model_copy, so the new "
            "values are still not validated at run time; build a new model when they "
            "come from outside. check --fix --unsafe-fixes rewrites the call and adds "
            "the import. The rewrite is unsafe because another class with a model_copy "
            "method may not support copy.replace. Enable rules: "
            "{pydantic/prefer-copy-replace: hint}, or select pydantic/prefer-copy-replace."
        ),
        canonical=(
            "Copy Pydantic models with copy.replace(model, field=value) except "
            "when the copy must preserve Self or a type variable"
        ),
        config=("rules", "overrides", "project.python_version"),
        subject="{fields}",
    )
