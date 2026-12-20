from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class PreferExplicitElse(Rule):
    name = "idioms/prefer-explicit-else"
    code = name
    category = Category.IDIOMS
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A bare return separates two alternative actions at the end of a function.",
        rationale=(
            "An explicit else shows that only one of the two calls runs. This rule "
            "checks the last two statements in each production function, including "
            "async and nested functions. The if must contain one call and a bare "
            "return, with no elif or else. The final statement must also be a call. "
            "Either call may be awaited. Empty guards, value returns, raising "
            "branches and choices inside loops or exception handlers are outside "
            "this convention."
        ),
        bad=(
            "async def send(chunk):\n"
            "    if not connected():\n"
            "        logger.warning('Offline')\n"
            "        return\n"
            "    await media.send(chunk)"
        ),
        good=(
            "async def send(chunk):\n"
            "    if not connected():\n"
            "        logger.warning('Offline')\n"
            "    else:\n"
            "        await media.send(chunk)"
        ),
        fix=(
            "Keep the condition and the first call. Remove the bare return and "
            "put the second call in an else branch. This also avoids Ruff RET505."
        ),
        canonical="Use an explicit else for the second of two final actions and remove the bare return",
        config=("rules", "overrides"),
        smell="A return hides the choice between two final calls.",
        no_smell="An empty guard returns before the function does any work.",
        repair="Use an explicit else for the second action and remove the bare return.",
    )
