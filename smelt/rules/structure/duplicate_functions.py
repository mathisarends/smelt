from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class DuplicateFunction(Rule):
    name = "complexity/duplicate-function"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A function or method repeats another one's code.",
        rationale=(
            "Copy-pasted helpers drift: a fix or a changed message lands in one "
            "copy and the others keep the old behavior, and readers cannot tell "
            "whether the difference is intended. This opt-in review compares "
            "module-level functions with each other, and methods with each "
            "other, within each analyzed root package. It reports each one "
            "whose parameters, annotations, decorators and body are identical "
            "to another one's, ignoring names, docstrings, comments and "
            "formatting. A body needs at least three statements, counting "
            "nested ones, so trivial one-liners are not reported. Methods tied "
            "to their class are skipped: dunder methods and methods that use "
            "super(), __class__ or a name-mangled attribute. Matching code "
            "cannot prove that attributes with the same name hold the same "
            "kind of object. Nested functions, test files and separate root "
            "packages are not compared. Each copy gets its own finding with "
            "the other locations."
        ),
        bad=(
            "# app/tools/keyboard.py\n"
            "def _secret_entered(exact: bool) -> Effect:\n"
            "    if exact:\n"
            '        return Effect("Text entered.")\n'
            '    return Effect("Text entered with a slip.", break_chain=True)\n\n'
            "# app/tools/typing.py\n"
            "def _secret_entered(exact: bool) -> Effect:\n"
            "    if exact:\n"
            '        return Effect("Text entered.")\n'
            '    return Effect("Text entered with a slip.", break_chain=True)'
        ),
        good=(
            "# app/tools/effects.py\n"
            "def secret_entered(exact: bool) -> Effect:\n"
            "    if exact:\n"
            '        return Effect("Text entered.")\n'
            '    return Effect("Text entered with a slip.", break_chain=True)\n\n'
            "# app/tools/keyboard.py and app/tools/typing.py\n"
            "from app.tools.effects import secret_entered"
        ),
        fix=(
            "Keep one copy in a module both callers may import, usually in "
            "their nearest common package, and import it from there. Check "
            "architecture boundaries and import cycles when choosing the "
            "owner. Turn repeated methods into one function that receives "
            "what they read from self, or into a collaborator the classes "
            "share. Copies that must evolve independently keep a reasoned "
            "suppression. No automatic rewrite is performed. Enable rules: "
            "{complexity/duplicate-function: warning}, or select complexity/duplicate-function."
        ),
        canonical=(
            "Reuse an existing function instead of copying it; share one copy"
            " from a common module"
        ),
        config=("rules",),
    )
