from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class PreferSelfReturn(Rule):
    name = "typing/prefer-self-return"
    code = name
    category = Category.TYPING
    requires = frozenset({Index.SYNTAX})
    fix_availability = FixAvailability.SOMETIMES
    doc = RuleDoc(
        summary="A method returns self or a new instance of its class but names the class as its return type.",
        rationale=(
            "Called on a subclass, such a method returns the subclass, but a type "
            "checker sees the class that the annotation names. Self says what the "
            "method does and survives a rename. The rule reports a method that is "
            "annotated with its own class when every returned value is self or a "
            "new instance made with cls(...), type(self)(...) or "
            "self.__class__(...). Ruff's PYI034 covers __new__, __enter__ and "
            "in-place operators, so this rule leaves them out. A project subclass "
            "whose override names another class is listed in the finding; "
            "overrides in tests or in classes with unresolved bases are not seen."
        ),
        bad=(
            "class ApiError(Exception):\n"
            "    @classmethod\n"
            "    def from_response(cls, body: str) -> ApiError:\n"
            "        return cls(body)"
        ),
        good=(
            "from typing import Self\n\n"
            "class ApiError(Exception):\n"
            "    @classmethod\n"
            "    def from_response(cls, body: str) -> Self:\n"
            "        return cls(body)"
        ),
        fix=(
            "Annotate the result with Self, or Self | None, and change an "
            "override the finding names too. Import Self from typing_extensions "
            "where the project supports Python 3.10. check --fix --unsafe-fixes "
            "can rewrite the annotation when no override is affected; run a type "
            "checker afterwards. Keep the class name with a reasoned suppression "
            "where a library reads the annotation and does not know Self."
        ),
        canonical="Annotate methods that return self or cls(...) with Self, not with their own class",
        config=("rules", "overrides", "project.python_version"),
    )
