from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class InlineCallArgument(Rule):
    name = "complexity/inline-call-argument"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary=(
            "An awaited result, eager comprehension or builtin reduction is passed "
            "directly as a call argument."
        ),
        rationale=(
            "Naming an intermediate value before passing it on separates the "
            "suspension point or collection transformation from the construction "
            "or call that consumes it, and gives the value a name in tracebacks and "
            "debuggers. This opt-in syntax review reports a direct positional or "
            "named keyword argument in production code. It covers await "
            "expressions (including nested forms such as await f(await g())), "
            "list, set and dict comprehensions (even when complexity/excess-comprehension-steps accepts their "
            "internal logic) and an unshadowed builtin all, any, max, min, "
            "sorted or sum reducing a generator (name the whole reduction so the "
            "generator stays lazy). It applies to any call without inferring "
            "constructors or runtime types and reports each argument once. Plain "
            "awaits, return await, named values, other calls and attribute reads, "
            "generator expressions passed directly, starred arguments and values "
            "nested inside another argument expression are outside scope. "
            "Arguments within lambdas, comprehensions, conditional expressions, "
            "boolean operators, while conditions, chained comparisons and assert "
            "messages are skipped because extraction would change when or how "
            "often they run. Tests are excluded."
        ),
        bad=(
            "async def to_response(browser, result):\n"
            "    return Response(\n"
            "        text=await browser.clipboard.read(),\n"
            "        users=[to_user(user) for user in result.users],\n"
            "        active=sum(user.active for user in result.users),\n"
            "    )"
        ),
        good=(
            "async def to_response(browser, result):\n"
            "    text = await browser.clipboard.read()\n"
            "    users = [to_user(user) for user in result.users]\n"
            "    active = sum(user.active for user in result.users)\n"
            "    return Response(text=text, users=users, active=active)"
        ),
        fix=(
            "Assign the value to a local variable in the statement before the call "
            "and pass that variable; a named keyword supplies a suggested variable "
            "name. Preserve the callable lookup, argument evaluation order, guards "
            "and suspension points: moving an argument before the call can "
            "evaluate it before earlier arguments or the callable itself. Do not "
            "eagerly materialize generator expressions. No automatic rewrite is "
            "performed. Enable complexity/inline-call-argument under rules "
            "at the root or in a package override. "
            "Reasoned inline suppressions are supported."
        ),
        canonical=(
            "Bind awaited results, comprehensions and builtin reductions to a"
            " local name before passing them as arguments"
        ),
        config=("rules", "style.overrides"),
    )
