from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ForbiddenGeneratorUnpacking(Rule):
    name = "complexity/forbidden-generator-unpacking"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A call unpacks a generator expression into positional arguments.",
        rationale=(
            "In `f(*(transform(x) for x in xs))`, readers have to follow both "
            "the transformation and the expansion into arguments. Python consumes "
            "the generator before entering the function. Smelt reports each call "
            "in production code once, at the first such `*`, and records the "
            "locations of any others. The check applies to functions, methods "
            "and constructors. It skips tests, ordinary generator arguments like "
            "`sum(x for x in xs)`, named inputs like `zip(*rows)`, starred list "
            "comprehensions, keyword unpacking, collection displays and assignments."
        ),
        bad=(
            "async def collect(jobs):\n"
            "    return await asyncio.gather(\n"
            "        *(job.task for job in jobs), return_exceptions=True\n"
            "    )"
        ),
        good=(
            "async def collect(jobs):\n"
            "    tasks = [job.task for job in jobs]\n"
            "    return await asyncio.gather(*tasks, return_exceptions=True)"
        ),
        fix=(
            "Name the inputs and pass `*items`. For a set intersection, consider "
            "a loop with `intersection_update` on a fresh set. Pass a generator "
            "directly only if the API accepts an iterable. Keep concurrent work "
            "concurrent and preserve exception handling. Repair manually because "
            "moving expressions can change evaluation order, side effects or "
            "whether the code runs at all."
        ),
        canonical=(
            "Name the inputs before passing `*items` to a call or use a loop for "
            "a collection operation. Keep concurrent work concurrent"
        ),
        smell="A call builds and unpacks its positional arguments in one expression.",
        no_smell=(
            "For a short, clear transpose with zip, document a local exception "
            "with a reason."
        ),
        repair=(
            "Name the inputs and pass `*items` or use a collection loop, preserving "
            "evaluation order and concurrency."
        ),
        config=("rules", "overrides"),
    )


class InlineCallArgument(Rule):
    name = "complexity/inline-call-argument"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary=(
            "An awaited result, eager comprehension, builtin reduction or "
            "conditional expression that spans more than one line is passed "
            "directly as a call argument."
        ),
        rationale=(
            "Naming an intermediate value before passing it on separates the "
            "suspension point, collection transformation or decision from the "
            "construction or call that consumes it, and gives the value a name in "
            "tracebacks and debuggers. This opt-in syntax review reports a direct "
            "positional or named keyword argument in production code. It covers "
            "await expressions (including nested forms such as await f(await g())), "
            "list, set and dict comprehensions (even when complexity/excess-comprehension-steps accepts their "
            "internal logic), an unshadowed builtin all, any, max, min, "
            "sorted or sum reducing a generator (name the whole reduction so the "
            "generator stays lazy) and a conditional expression (`a if test else b`) "
            "that spans more than one line in the source as written. A conditional "
            "expression on one line is not reported, whatever its length; "
            "enclosing parentheses do not count towards its lines. It applies to "
            "any call without inferring constructors or runtime types and reports "
            "each argument once. Plain awaits, return await, named values, other "
            "calls and attribute reads, generator expressions passed directly, "
            "starred arguments and values nested inside another argument "
            "expression are outside scope. "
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
            "        retry_at=result.schedule.next_attempt_at\n"
            '        if result.schedule.status == "waiting_for_retry"\n'
            "        else None,\n"
            "    )"
        ),
        good=(
            "async def to_response(browser, result):\n"
            "    text = await browser.clipboard.read()\n"
            "    users = [to_user(user) for user in result.users]\n"
            "    active = sum(user.active for user in result.users)\n"
            "    retry_at = (\n"
            "        result.schedule.next_attempt_at\n"
            '        if result.schedule.status == "waiting_for_retry"\n'
            "        else None\n"
            "    )\n"
            "    return Response(text=text, users=users, active=active, retry_at=retry_at)"
        ),
        fix=(
            "Assign the value to a local variable in the statement before the call "
            "and pass that variable; a named keyword supplies a suggested variable "
            "name. Bind a conditional expression whole, with its test and both "
            "branches. Preserve the callable lookup, argument evaluation order, "
            "guards and suspension points: moving an argument before the call, a "
            "conditional expression included, can evaluate it before earlier "
            "arguments or the callable itself. Do not "
            "eagerly materialize generator expressions. No automatic rewrite is "
            "performed. Enable complexity/inline-call-argument under rules "
            "at the root or in a package override. "
            "Reasoned inline suppressions are supported."
        ),
        canonical=(
            "Bind awaited results, comprehensions, builtin reductions and"
            " conditional expressions that span more than one line to a local name"
            " before passing them as arguments"
        ),
        config=("rules", "overrides"),
    )
