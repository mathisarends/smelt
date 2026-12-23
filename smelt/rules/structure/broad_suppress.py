from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class ForbiddenBroadSuppress(Rule):
    name = "idioms/forbidden-broad-suppress"
    code = name
    category = Category.IDIOMS
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="contextlib.suppress receives Exception or BaseException.",
        rationale=(
            "It hides a misspelled attribute as well as the expected failure, and it "
            "leaves no trace. BaseException also hides KeyboardInterrupt and task "
            "cancellation. Ruff's BLE001 and S110 report the same mistake in an except "
            "handler but not in suppress, and SIM105 even suggests suppress as the "
            "replacement for a handler that passes. The rule resolves suppress, "
            "Exception and BaseException through module-level imports, also with an "
            "alias, and skips names that the module binds again. A broad class among "
            "narrow ones counts. A tuple of exceptions that is unpacked from a variable "
            "is not resolved, and tests are not checked."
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
            "Remove suppress if the block cannot raise. Otherwise name the expected "
            "exceptions. If the layer cannot import a library error, translate it to "
            "a project error in the adapter. When stopping an asyncio task, call "
            "task.cancel() then use results = await asyncio.gather(task, "
            "return_exceptions=True). Inspect results[0] for a cleanup failure and "
            "handle or log it. Cancellation of the waiting caller still propagates. "
            "Catching CancelledError and passing can swallow that cancellation, "
            "while except Exception does not catch asyncio.CancelledError. For "
            "ordinary cleanup that must continue after an error, catch Exception "
            "and log it with logger.exception. Never suppress BaseException. Enable "
            "rules: {idioms/forbidden-broad-suppress: warning}, or select "
            "idioms/forbidden-broad-suppress."
        ),
        canonical="Suppress only named, expected exceptions, never Exception or BaseException",
        config=("rules", "overrides"),
        smell="Any error in the block disappears without a trace.",
        no_smell="The last cleanup step of a process, with the reason in an inline exception.",
        repair="Remove redundant suppress blocks or name the expected exceptions. Preserve caller cancellation.",
        subject="{exception}",
    )
