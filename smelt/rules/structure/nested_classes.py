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
            "A module-level class gives a type its own name and keeps the containing "
            "operation or test class focused. This opt-in convention covers production "
            "code, tests and test support. In test files, a test_ function or method "
            "may keep two kinds of classes. The first is a subclass whose only member "
            "is a method with a single raise or a return of a literal. Neither "
            "definition may have decorators. The class name must have one direct "
            "constructor call and no other uses. Smelt counts call sites without "
            "predicting runtime executions. The second is a class whose body is one "
            "statement: pass, ... or a single name that is assigned, annotated or "
            "both. It may carry dataclasses.dataclass and no other decorator. Its "
            "bases and their keyword arguments are free. Such a class is still "
            "reported when the file holds a copy: another class statement with the "
            "same name, decorators, type parameters, bases, keyword arguments and "
            "body, whatever its comments and layout. Every nested copy is reported, "
            "including the first, because one shared class can replace them. "
            "Definitions inside a recognized pytest.raises block stay local because "
            "creating the class itself may raise. A class inside a conditional at module "
            "scope stays at module scope. Smelt checks enclosing bindings in bases, "
            "decorators, annotations, the class body and method bodies. A handler "
            "that closes over a route table or subclasses a locally imported base "
            "stays quiet. Matching names can hide a candidate. Smelt cannot infer "
            "framework contracts, dynamic lookup or whether each call needs a fresh type."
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
            "internal types private. Check public paths, class identity and registration "
            "order first. Preserve intentional framework nesting with a reasoned exception."
        ),
        canonical=(
            "Define independent classes at module scope. Tests may keep single-use "
            "minimal doubles, empty or one-attribute classes without a copy in their "
            "file and definitions inside pytest.raises"
        ),
        config=("rules", "overrides", "project.test_roots"),
        smell="A nested class uses no bindings from its enclosing function or class.",
        no_smell="A class that uses enclosing bindings; in tests also a small double, an empty or one-attribute class without a copy in its file or a class inside pytest.raises. Code under test that caches or registers per class needs a new class on every run; keep such a test class with a reasoned suppression.",
        repair="Move the class to module scope and update its references.",
        subject="{owner}.{class}",
    )
