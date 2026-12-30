from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class ForbiddenBroadSuppress(Rule):
    name = "idioms/forbidden-broad-suppress"
    code = name
    category = Category.IDIOMS
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="contextlib.suppress receives Exception or BaseException.",
        rationale=(
            "Suppressing Exception hides a misspelled attribute as well as the "
            "expected failure, and it leaves no trace. BaseException also hides "
            "KeyboardInterrupt and task cancellation. Ruff's BLE001 and S110 "
            "report the same mistake in an except handler but not in suppress. A "
            "broad class among narrow ones counts. A tuple of exceptions that is "
            "unpacked from a variable is not resolved, and tests are not checked."
        ),
        bad=(
            "import contextlib\n\n"
            "async def close(client: Client) -> None:\n"
            "    with contextlib.suppress(Exception):\n"
            "        await client.close()"
        ),
        good=(
            "import contextlib\n\n"
            "async def close(client: Client) -> None:\n"
            "    with contextlib.suppress(ConnectionError, TimeoutError):\n"
            "        await client.close()"
        ),
        fix=(
            "Remove suppress if the block cannot raise. Otherwise name the "
            "expected exceptions. When stopping an asyncio task, call "
            "task.cancel(), then await asyncio.gather(task, "
            "return_exceptions=True) and check the result for a cleanup failure; "
            "cancellation of the waiting caller still propagates. For cleanup "
            "that must continue after an error, catch Exception and log it with "
            "logger.exception. Never suppress BaseException."
        ),
        canonical="Suppress only named, expected exceptions, never Exception or BaseException",
        config=("rules", "overrides"),
        smell="Any error in the block disappears without a trace.",
        no_smell="The last cleanup step of a process, with the reason in an inline exception.",
        repair="Remove redundant suppress blocks or name the expected exceptions. Preserve caller cancellation.",
        subject="{exception}",
    )
