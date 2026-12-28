from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class MisplacedLocalHelper(Rule):
    name = "layout/misplaced-local-helper"
    code = name
    category = Category.LAYOUT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A local helper can live at module scope or on the enclosing class.",
        rationale=(
            "A reader can follow the enclosing operation more easily when its independent "
            "steps have separate definitions. This opt-in review covers undecorated def "
            "and async def statements directly inside a production module function or "
            "a method of a non-generic module class. Each use must be a call or a direct "
            "argument, including callbacks such as sorted(items, key=position). "
            "A helper that reads only self from an undecorated instance method belongs "
            "on the class. Other captures, dependencies in defaults and annotations, "
            "rebindings, returned functions, unused helpers and tests stay quiet. "
            "This is a lexical review. Dynamic lookup, changes in callable identity, "
            "inheritance and definition-time effects require manual review."
        ),
        bad=(
            "def ordered(items):\n"
            "    def position(item):\n"
            "        return item.position\n"
            "    return sorted(items, key=position)"
        ),
        good=(
            "def ordered(items):\n"
            "    return sorted(items, key=_position)\n\n"
            "def _position(item):\n"
            "    return item.position"
        ),
        fix=(
            "Move an independent helper to a private module function. When it needs "
            "only self, make it a private instance method and pass the bound method "
            "to callbacks. Check for name collisions and preserve defaults and annotations."
        ),
        canonical="Use private module functions for independent local helpers and private methods for helpers that only capture self",
        config=("rules", "overrides", "project.test_roots"),
        smell="A local helper uses no enclosing state or only the method receiver.",
        no_smell="A closure needs an argument or local variable of the caller. Tests are not reviewed.",
        repair="Move the helper and update its calls and callback references. If the new function exceeds the module's complexity/excess-private-definitions limit, split the module by responsibility; do not raise the limit or suppress.",
        subject="{owner}.{helper}",
    )
