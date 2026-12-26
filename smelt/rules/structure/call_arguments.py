from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc

_ARGUMENT_SCOPE = (
    "Smelt checks direct positional and named keyword arguments in production "
    "code. It skips starred arguments, lambdas, comprehension bodies, conditional "
    "branches, boolean operators and while tests. Moving a value out of these "
    "contexts can change when or how often it is evaluated."
)
_EXTRACTION = (
    " Preserve the order of callable lookup and argument evaluation. Smelt "
    "suggests a keyword as a local name only when the module neither reads "
    "nor binds that name. There is no automatic rewrite."
)


class ForbiddenGeneratorUnpacking(Rule):
    name = "complexity/forbidden-generator-unpacking"
    code = name
    category = Category.COMPLEXITY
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


class InlineAggregateArgument(Rule):
    name = "complexity/inline-aggregate-argument"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A call receives the result of a builtin reduction over a generator.",
        rationale=(
            "A name separates the calculation from the call that consumes its result. "
            "The first argument to an unshadowed builtin `all`, `any`, `max`, "
            "`min`, `sorted` or `sum` must be a synchronous generator expression. "
            "Passing a generator directly is fine. Reductions with unpacked "
            "arguments, chained comparisons and assert messages are skipped. "
            + _ARGUMENT_SCOPE
        ),
        bad="return Summary(total=sum(item.price for item in items))",
        good=("total = sum(item.price for item in items)\nreturn Summary(total=total)"),
        fix=(
            "Bind the whole reduction before the call. Keep the generator lazy "
            "so that `any` and `all` can still short-circuit." + _EXTRACTION
        ),
        canonical="Name the result of a builtin reduction over a generator before passing it to a call",
        config=("rules", "overrides"),
    )


class InlineAwaitArgument(Rule):
    name = "complexity/inline-await-argument"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="An awaited result is passed directly to a call.",
        rationale=(
            "Naming the result makes the suspension point visible before the "
            "consuming call. Nested awaits such as `await f(await g())` count "
            "when the inner await is itself a direct argument. A plain "
            "`return await f()` is fine. " + _ARGUMENT_SCOPE
        ),
        bad="async def read(client):\n    return Response(text=await client.read())",
        good=(
            "async def read(client):\n"
            "    text = await client.read()\n"
            "    return Response(text=text)"
        ),
        fix="Assign the awaited result to a local and keep the suspension behind its guards."
        + _EXTRACTION,
        canonical="Name awaited results before passing them to a call",
        config=("rules", "overrides"),
    )


class InlineComprehensionArgument(Rule):
    name = "complexity/inline-comprehension-argument"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A list, set or dict comprehension is passed directly to a call.",
        rationale=(
            "A local name separates the transformation from its use. Even a "
            "simple mapping accepted by `complexity/excess-comprehension-steps` "
            "builds a collection. Direct generators, chained comparisons and "
            "assert messages are skipped. " + _ARGUMENT_SCOPE
        ),
        bad="return Response(users=[to_user(row) for row in rows])",
        good="users = [to_user(row) for row in rows]\nreturn Response(users=users)",
        fix="Assign the collection to a local and pass its name." + _EXTRACTION,
        canonical="Name list, set and dict comprehensions before passing them to a call",
        config=("rules", "overrides"),
    )


class InlineConditionalArgument(Rule):
    name = "complexity/inline-conditional-argument"
    code = name
    category = Category.COMPLEXITY
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A multiline conditional expression is passed directly to a call.",
        rationale=(
            "A decision spread across lines can hide the surrounding arguments. "
            "Only line breaks inside `a if test else b` count. Wrapping the "
            "call or the enclosing parentheses alone is fine. A formatter can "
            "change the result. Chained comparisons and assert messages are "
            "skipped. " + _ARGUMENT_SCOPE
        ),
        bad=(
            "notify(\n"
            "    retry_at=schedule.next_attempt_at\n"
            '    if schedule.status == "waiting_for_another_attempt"\n'
            "    else None\n"
            ")"
        ),
        good=(
            "retry_at = (\n"
            "    schedule.next_attempt_at\n"
            '    if schedule.status == "waiting_for_another_attempt"\n'
            "    else None\n"
            ")\n"
            "notify(retry_at=retry_at)"
        ),
        fix="Bind the whole conditional so that only the chosen branch runs."
        + _EXTRACTION,
        canonical="Name multiline conditional expressions before passing them to a call",
        config=("rules", "overrides"),
    )
