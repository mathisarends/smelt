from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class UnboundedTestWait(Rule):
    scope = "test"
    activation = POLICIES["tests/unbounded-wait"]
    name = "tests/unbounded-wait"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A known test wait has no local deadline, or the scheduler clock is replaced.",
        rationale=(
            "A wedged subprocess or event wait can hang a suite. The rule reports "
            "subprocess calls without their own timeout, and awaited asyncio "
            "events, tasks, futures and processes without an enclosing wait_for "
            "or timeout context. A pytest.mark.timeout with a limit bounds every "
            "wait of the test but needs the pytest-timeout plugin, which is not "
            "checked. Smelt follows one call to a helper in the same file; "
            "deadlines set outside the test file are not seen, and "
            "tests.timeout_helpers lists your own guards. Replacing the clock of "
            "a running event loop is reported too, because deadlines on that "
            "clock can stop. Set polling_loops on the rule entry to true to also "
            "review while loops that only sleep until a state changes."
        ),
        bad="def test_import():\n    subprocess.run([sys.executable, '-c', 'import app'], check=True)",
        good="def test_import():\n    result = subprocess.run([sys.executable, '-c', 'import app'], capture_output=True, timeout=10, check=False)\n    assert result.returncode == 0, result.stderr",
        fix=(
            "Use a timeout at the blocking process call or around the async wait. "
            "When replacing the scheduler clock, keep an independent real-time "
            "guard such as a parent-process timeout. For a polling loop, await a "
            "public completion signal within a deadline, or put the loop inside "
            "that deadline. Do not expose private state to get a signal."
        ),
        canonical="Bound every wait in tests with a timeout",
        config=(
            "rules",
            "rules.tests/unbounded-wait.polling_loops",
            "tests.timeout_helpers",
            "tests.quality_exclude",
        ),
    )


class RealTimeWait(Rule):
    scope = "test"
    name = "tests/real-time-wait"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test or fixture sleeps for a fixed time.",
        rationale=(
            "A fixed sleep guesses how long the code needs. Too short, the test "
            "fails on a loaded machine; long enough, every run pays for it. The "
            "rule reports time.sleep and awaited asyncio, anyio and trio sleeps "
            "in tests, fixtures, setup functions and helpers in the same file. "
            "sleep(0) is allowed, and so are sleeps that simulate something slow "
            "inside a double or a background task. A polling loop that ends when "
            "a state changes is not reported, because it mostly waits for a "
            "browser, server or database that sends no signal."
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
        fix=(
            "Wait for an asyncio.Event, future, queue or task that the code "
            "signals, with a deadline around it. For code that waits by itself, "
            "inject a clock or a sleep function and advance it. A shorter sleep "
            "makes the test less reliable."
        ),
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
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test asserts how long the code took.",
        rationale=(
            "Run time depends on the machine and its load, so an upper limit "
            "fails at random and a lower limit makes every run wait. The rule "
            "reports an assertion on the difference of two clock readings, also "
            "when a helper in the same file measures it. Comparing a reading with "
            "a deadline, such as assert monotonic() < deadline, is allowed. Tests "
            "that patch or freeze the clock are not reported. Timer objects, "
            "durations the code reports about itself and helpers in other files "
            "are not seen."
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
        fix=(
            "Assert what makes the code fast or slow: the number of calls, the "
            "order of events, or that work overlaps. Inject a clock to check a "
            "delay. Move real speed measurements to a separate benchmark suite. A "
            "wider limit is not a fix."
        ),
        canonical="Assert events or call counts, not how long the code took",
        smell="The limit stands for a behaviour the test could check directly, such as caching, concurrency or an early return.",
        no_smell="A benchmark measures time on purpose; keep it in a separate suite that tests.quality_exclude lists, or give its suppression that reason.",
        repair="Assert the events or the number of calls that make the code fast; measure speed in a separate benchmark suite.",
        group_by=("clock",),
        subject="{function}",
        config=("rules", "tests.quality_exclude"),
    )
