from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ForbiddenNestedClass(Rule):
    name = "layout/forbidden-nested-class"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        before_edit=True,
        summary="An independent class is nested inside a class or function.",
        rationale=(
            "A module-level class gives a type its own name and keeps the "
            "containing code focused. The rule covers production code, tests and "
            "test support. In a test, a double with one trivial method constructed "
            "once may stay local, and so may an empty or one-attribute class "
            "without a copy in the file and a class inside pytest.raises. Set "
            "tests: allow to skip files under project.test_roots when most tests "
            "define their own example classes, as in a plugin library. Smelt "
            "cannot infer framework contracts or whether each call needs a fresh "
            "type."
        ),
        bad=(
            "class TestResponse:\n"
            "    class ResponseModel(BaseModel):\n"
            "        name: str\n\n"
            "    def test_name(self):\n"
            "        assert self.ResponseModel(name='Ada').name == 'Ada'"
        ),
        good=(
            "class _ResponseModel(BaseModel):\n"
            "    name: str\n\n"
            "class TestResponse:\n"
            "    def test_name(self):\n"
            "        assert _ResponseModel(name='Ada').name == 'Ada'"
        ),
        fix=(
            "Move the class to module scope and update qualified references. Keep "
            "internal types private. Keep intentional framework nesting, or a "
            "test class that must be fresh on every run, with a reasoned "
            "suppression."
        ),
        canonical=(
            "Define independent classes at module scope. Tests may keep single-use "
            "minimal doubles, empty or one-attribute classes without a copy in their "
            "file and definitions inside pytest.raises"
        ),
        config=(
            "rules",
            "rules.layout/forbidden-nested-class.tests",
            "overrides",
            "project.test_roots",
        ),
        smell="A nested class uses no bindings from its enclosing function or class.",
        no_smell=(
            "A class that uses enclosing bindings can stay local. Tests need no "
            "suppression for a single-use minimal double, an empty or one-attribute "
            "class without a copy in the file or a class inside pytest.raises."
        ),
        repair=(
            "Move the class to module scope and update its references. Suppress "
            "a reported test class only if it must stay local, for example when "
            "a per-class cache requires a fresh type on each run."
        ),
        subject="{owner}.{class}",
    )
