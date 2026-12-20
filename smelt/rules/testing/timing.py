from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.rules.base import GuideTarget


class UnboundedTestWait(Rule):
    scope = "test"
    activation = POLICIES["tests/unbounded-wait"]
    name = "tests/unbounded-wait"
    code = name
    category = Category.TESTS
    default_severity = Severity.WARNING
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A known test wait has no local deadline, or the scheduler clock is replaced.",
        rationale="A wedged subprocess or known Event.wait can hang a suite. This opt-in review aid checks subprocess.run/call/check_call/check_output and typed Popen wait/communicate calls for their own timeout, and awaited asyncio Event/Task/Future or subprocess Process waits for enclosing wait_for or timeout contexts. Async processes come from awaited create_subprocess_exec/shell factories or explicit Process annotations, including known fixture returns. Each wait/communicate needs its own guard; an earlier bounded read or a preceding kill does not bound a later exit wait. Configured qualified timeout helpers can supply guards, also as a decorator of the test. A pytest.mark.timeout with a limit on the test, its class or in the module's pytestmark bounds every wait of the test, including a synchronous subprocess. The nearest mark wins, and timeout(0) or timeout(None) sets no deadline. The mark needs the pytest-timeout plugin, which is not checked. One direct call to an unambiguous, undecorated, non-generator same-file helper is followed, including nested helpers and async helpers explicitly awaited or passed to asyncio.run. Findings identify the operation inside that helper and its caller. An enclosing caller deadline can bound async waits but never a synchronous subprocess. Uncalled definitions, unexecuted coroutines, callbacks, imported helper bodies, further helper calls, fixture execution, marks inherited from a base class, runner deadlines configured outside the test file and general task flow remain outside inference. Replacing the time method on a known running asyncio loop is reported separately because deadlines on that same clock can stop too. Controlled domain clocks, positive sleeps and a single sleep(0) yield are not prohibited. Set rules.tests/unbounded-wait.polling_loops to true to also review a while loop whose only statement is an awaited asyncio.sleep(0) and whose condition reads a state: a name, attribute, item or length, alone, negated, compared or combined with and/or. When the awaited work fails before it changes that state, such a loop never ends. Ordering against anything but a literal can be a deadline and stays quiet, as do conditions with other calls, endless loops, loops with another statement and positive sleeps.",
        bad="def test_import():\n    subprocess.run([sys.executable, '-c', 'import app'], check=True)",
        good="def test_import():\n    result = subprocess.run([sys.executable, '-c', 'import app'], capture_output=True, timeout=10, check=False)\n    assert result.returncode == 0, result.stderr",
        fix="Use a timeout at the blocking process boundary or around a known async wait. When replacing the scheduler clock, retain an independent real-time guard such as a parent-process timeout. For a polling loop, await a public completion signal within a deadline chosen for the test, or put the loop inside that deadline. Do not expose private state to get a signal. Preserve bounded polling at real external boundaries. Findings sharing the same helper operation and diagnosis form a shared_helper presentation group with one repair and every affected test call site. JSON retains individual findings and identities; grouping does not change suppression, debt, severity totals or changed/staged scope.",
        canonical="Bound every wait in tests with a timeout",
        config=(
            "rules",
            "rules.tests/unbounded-wait.polling_loops",
            "tests.timeout_helpers",
            "tests.quality_exclude",
        ),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        if ctx.config.tests.polling_loops:
            return f"{self.doc.canonical}, including loops that only yield until a state changes"
        return super().guide(ctx, target)


class RealTimeWait(Rule):
    scope = "test"
    name = "tests/real-time-wait"
    code = name
    category = Category.TESTS
    default_severity = Severity.WARNING
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test or fixture sleeps for a fixed time.",
        rationale=(
            "A fixed sleep guesses how long the code needs. Too short, the test fails on a loaded machine; long enough, every run pays for it. "
            "The review recognizes time.sleep and awaited asyncio.sleep, anyio.sleep and trio.sleep, including import aliases, in tests, pytest fixtures, unittest and xunit setup functions, "
            "and in same-file helpers that a test calls, awaits or passes to asyncio.run. "
            "sleep(0) only yields and is allowed. So are sleeps that simulate something slow: in nested functions and lambdas handed to the code under test, in methods other than tests and setup functions, "
            "in coroutines passed to create_task or wait_for, and inside pytest.raises or assertRaises, where the expected error interrupts them. "
            "Tests that use trio's autojump_clock or mock_clock skip the time and are not reported. "
            "A sleep in a loop that waits for a state is not reported, because such loops mostly wait for a browser, server or database that sends no signal: "
            "a while loop whose condition reads a state, and an endless while loop or a loop over range, itertools.count or itertools.repeat that a branch or a successful try leaves with break or return. "
            "A sleep in a loop with a fixed count or duration and no conditional exit is reported. "
            "Helpers in other files, further helper calls and durations that are zero only at run time are not inferred."
        ),
        bad=(
            "async def test_publishes_the_order():\n"
            "    bus = Bus()\n"
            "    received = []\n"
            "    bus.subscribe(received.append)\n"
            "    await bus.publish('order-1')\n"
            "    await asyncio.sleep(0.05)\n"
            "    assert received == ['order-1']"
        ),
        good=(
            "async def test_publishes_the_order():\n"
            "    bus = Bus()\n"
            "    received = asyncio.Queue()\n"
            "    bus.subscribe(received.put_nowait)\n"
            "    await bus.publish('order-1')\n"
            "    async with asyncio.timeout(1):\n"
            "        assert await received.get() == 'order-1'"
        ),
        fix="Wait for an asyncio.Event, future, queue or task that the code signals, with a deadline around it. For code that waits by itself, inject a clock or a sleep function and advance it. A shorter sleep is not a fix: it makes the test less reliable.",
        canonical="Wait for an event, future or queue, or inject a clock; do not sleep",
        smell="The sleep gives background work time to finish, or lets a real timeout expire.",
        no_smell="A suite against a real device, browser or recording may need time to pass; exempt its directory with one reasoned ignore entry instead of a suppression for each sleep.",
        repair="Wait for an event, future or queue the code signals, or inject a clock; a shorter sleep is not a fix.",
        group_by=("scope",),
        subject="{function}",
        config=("rules", "tests.quality_exclude"),
    )


class ElapsedTimeAssertion(Rule):
    scope = "test"
    name = "tests/elapsed-time-assertion"
    code = name
    category = Category.TESTS
    default_severity = Severity.WARNING
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test asserts how long the code took.",
        rationale=(
            "Run time depends on the machine and its load, so an upper limit fails at random and a lower limit makes every run wait. "
            "The review recognizes assert comparisons and unittest comparison assertions on the difference of two clock readings: time.time, monotonic, perf_counter and process_time with their _ns variants, "
            "timeit.default_timer, the asyncio loop's time, anyio and trio current_time, and datetime.now or utcnow. "
            "The readings and the difference can have names, be converted with arithmetic, round, int, float, abs or total_seconds, or come from a same-file helper that returns the time it measured. "
            "Comparing a reading with a deadline, such as assert monotonic() < deadline, is allowed, and so is comparing it with a timestamp the code recorded. "
            "Tests that patch or freeze the clock, or use trio's autojump_clock or mock_clock, are not reported. "
            "Timer objects, durations the code reports about itself, readings kept in containers and helpers in other files are not inferred."
        ),
        bad=(
            "async def test_loads_pages_in_parallel():\n"
            "    start = perf_counter()\n"
            "    await load(['a', 'b', 'c'])\n"
            "    assert perf_counter() - start < 0.2"
        ),
        good=(
            "async def test_loads_pages_in_parallel():\n"
            "    client = FakeClient(release_after=3)\n"
            "    async with asyncio.timeout(1):\n"
            "        await load(['a', 'b', 'c'], client)\n"
            "    assert client.most_open_requests == 3"
        ),
        fix="Assert what makes the code fast or slow: the number of calls, the order of events, or that work overlaps. Inject a clock to check a delay. Move real speed measurements to a separate benchmark suite. A wider limit is not a fix.",
        canonical="Assert events or call counts, not how long the code took",
        smell="The limit stands for a behaviour the test could check directly, such as caching, concurrency or an early return.",
        no_smell="A benchmark measures time on purpose; keep it in a separate suite that tests.quality_exclude lists, or give its suppression that reason.",
        repair="Assert the events or the number of calls that make the code fast; measure speed in a separate benchmark suite.",
        group_by=("clock",),
        subject="{function}",
        config=("rules", "tests.quality_exclude"),
    )
