from __future__ import annotations

from textwrap import dedent, indent
from typing import TYPE_CHECKING

import pytest

from smelt.config import load_config
from smelt.diagnostics.violation import Severity
from smelt.engine.guide import build_guide, resolve_guide_target
from smelt.engine.native_core import project_context
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.diagnostics.violation import Violation


def test_same_file_helper_reports_the_unbounded_operation_it_runs(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/missing-outcome-check: warning, tests/unbounded-wait: warning}\n",
            "app/__init__.py": "",
            "tests/test_compiler.py": (
                "import subprocess\n"
                "def verify():\n"
                "    result = subprocess.run(['compiler'], check=False)\n"
                "    assert result.returncode == 0\n"
                "def test_compile():\n"
                "    verify()\n"
            ),
        },
    )
    [finding] = violations(tmp_path)
    assert (finding.code, finding.line) == ("tests/unbounded-wait", 3)
    assert finding.expected is not None
    assert finding.expected["helper"] == {
        "name": "verify",
        "call_line": 6,
        "definition_line": 2,
        "call_lines": [6],
    }
    path = tmp_path / "tests/test_compiler.py"
    path.write_text(path.read_text().replace("check=False", "check=False, timeout=10"))
    assert violations(tmp_path) == []
    path.write_text(path.read_text().replace("assert result.returncode == 0", "pass"))
    [finding] = violations(tmp_path)
    assert finding.code == "tests/missing-outcome-check"


def test_deadline_review_reports_unbounded_process_and_shared_clock(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/unbounded-wait: warning\n",
            "app/__init__.py": "",
            "tests/test_imports.py": "import subprocess\nimport asyncio\ndef test_import():\n    subprocess.run(command, check=True)\n    loop = asyncio.get_running_loop()\n    loop.time = lambda: 0.0",
        },
    )
    found = violations(tmp_path)
    assert len(found) == 2
    assert {finding.code for finding in found} == {"tests/unbounded-wait"}
    assert {finding.expected["kind"] for finding in found if finding.expected} == {
        "unbounded-wait",
        "scheduler-clock",
    }
    assert all(finding.severity.value == "warning" for finding in found)


def test_async_exit_wait_needs_its_own_guard_after_bounded_communication(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/unbounded-wait: warning\n",
            "app/__init__.py": "",
            "tests/conftest.py": "import asyncio\nimport pytest\n@pytest.fixture\nasync def process():\n    child = await asyncio.create_subprocess_exec('tool')\n    yield child",
            "tests/test_process.py": """
                import asyncio
                async def test_exit(process):
                    await asyncio.wait_for(process.communicate(), timeout=1)
                    process.kill()
                    await process.wait()
                async def test_bounded_exit(process):
                    async with asyncio.timeout(1):
                        await process.wait()
            """,
        },
    )
    [finding] = violations(tmp_path)
    assert finding.code == "tests/unbounded-wait"
    assert finding.line == 5
    assert finding.expected == {
        "test": "test_exit",
        "kind": "unbounded-wait",
        "operation": "asyncio.subprocess.Process.wait",
        "provenance": "fixture-inferred",
    }


TIMING_POLICY = "version: 3\nproject: {{root_packages: [app], test_roots: [tests]}}\nrules: {{{rules}}}\n"


def timing_findings(
    root: Path, source: str, rules: tuple[str, ...] = ("tests/real-time-wait",)
) -> list[Violation]:
    enabled = ", ".join(f"{rule}: warning" for rule in rules)
    write_project(
        root,
        {
            "smelt.yml": TIMING_POLICY.format(rules=enabled),
            "app/__init__.py": "",
            "tests/test_jobs.py": source,
        },
    )
    return violations(root)


@pytest.mark.parametrize(
    ("source", "line", "expected"),
    [
        pytest.param(
            """
            import asyncio
            async def test_job(job):
                job.start()
                await asyncio.sleep(0.05)
                assert job.done
            """,
            4,
            {
                "function": "test_job",
                "scope": "test",
                "operation": "asyncio.sleep",
                "duration": "0.05",
            },
            id="asyncio",
        ),
        pytest.param(
            """
            from time import sleep as pause
            SETTLE_SECONDS = 1
            def test_job(job):
                pause(SETTLE_SECONDS)
            """,
            4,
            {"operation": "time.sleep", "duration": "SETTLE_SECONDS"},
            id="aliased-time-sleep",
        ),
        pytest.param(
            "import anyio\nasync def test_job(job):\n    await anyio.sleep(delay=1)\n",
            3,
            {"operation": "anyio.sleep", "duration": "1"},
            id="anyio-keyword",
        ),
        pytest.param(
            "import trio\nasync def test_job(job):\n    await trio.sleep(1)\n",
            3,
            {"operation": "trio.sleep"},
            id="trio",
        ),
        pytest.param(
            """
            import time
            import pytest
            @pytest.fixture
            def server():
                process = start()
                yield process
                time.sleep(0.2)
            """,
            7,
            {"function": "server", "scope": "fixture"},
            id="fixture-teardown",
        ),
        pytest.param(
            """
            import time
            import unittest
            class JobTest(unittest.TestCase):
                def setUp(self):
                    time.sleep(0.2)
            """,
            5,
            {"function": "JobTest.setUp", "scope": "fixture"},
            id="unittest-setup",
        ),
        pytest.param(
            """
            import asyncio
            async def settle():
                await asyncio.sleep(0.01)
            async def test_start(job):
                await settle()
            async def test_stop(job):
                await settle()
            """,
            3,
            {"function": "settle", "scope": "helper"},
            id="shared-helper-once",
        ),
        pytest.param(
            """
            import asyncio
            def test_job(job):
                async def scenario():
                    await asyncio.sleep(0.01)
                asyncio.run(scenario())
            """,
            4,
            {"function": "scenario", "scope": "helper"},
            id="scenario-the-test-runs",
        ),
        pytest.param(
            """
            import time
            def test_job(job):
                for _ in range(3):
                    job.press()
                    time.sleep(0.01)
            """,
            5,
            {"duration": "0.01"},
            id="loop-with-a-fixed-count",
        ),
        pytest.param(
            """
            import time
            def test_job(job):
                presses = 0
                while presses < 3:
                    job.press()
                    time.sleep(0.01)
                    presses += 1
            """,
            6,
            {"duration": "0.01"},
            id="loop-with-a-counter",
        ),
        pytest.param(
            """
            import time
            def test_job(job):
                stop = time.monotonic() + 0.1
                while time.monotonic() < stop:
                    job.press()
                    time.sleep(0.01)
            """,
            6,
            {"duration": "0.01"},
            id="loop-with-a-fixed-duration",
        ),
        pytest.param(
            """
            import asyncio
            async def test_job(items):
                for item in items:
                    if item.last:
                        break
                    await asyncio.sleep(0.01)
            """,
            6,
            {"duration": "0.01"},
            id="loop-over-data",
        ),
        pytest.param(
            """
            import asyncio
            async def test_job(stream):
                async for event in stream:
                    if event.last:
                        break
                    await asyncio.sleep(0.01)
            """,
            6,
            {"duration": "0.01"},
            id="async-loop-over-data",
        ),
    ],
)
def test_sleeps_in_tests_and_fixtures_are_real_time_waits(
    tmp_path: Path, source: str, line: int, expected: dict[str, str]
) -> None:
    [finding] = timing_findings(tmp_path, source)

    assert (finding.code, finding.line) == ("tests/real-time-wait", line)
    assert finding.severity.value == "warning"
    assert finding.expected is not None
    assert {key: finding.expected[key] for key in expected} == expected


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """
            import asyncio, time, anyio
            async def test_job(job):
                await asyncio.sleep(0)
                await anyio.sleep(delay=0.0)
                time.sleep(0)
            """,
            id="zero",
        ),
        pytest.param(
            """
            import asyncio
            async def test_timeout(agent):
                async def slow_tool():
                    await asyncio.sleep(1)
                await agent.run(slow_tool)
            """,
            id="fake-handed-to-the-subject",
        ),
        pytest.param(
            """
            import asyncio
            class SlowSocket:
                async def send(self, message):
                    await asyncio.sleep(0.01)
            """,
            id="method-of-a-fake",
        ),
        pytest.param(
            """
            import time
            def test_timeout(client, monkeypatch):
                monkeypatch.setattr(client, "send", lambda: time.sleep(1))
            """,
            id="lambda-fake",
        ),
        pytest.param(
            """
            import asyncio
            async def test_cancel(scope):
                task = asyncio.create_task(asyncio.sleep(60))
                await scope.cancel(task)
            """,
            id="sleep-as-a-slow-task",
        ),
        pytest.param(
            """
            import asyncio
            async def later(event):
                await asyncio.sleep(0.01)
                event.set()
            async def test_late_event(job, event):
                task = asyncio.create_task(later(event))
                await asyncio.wait_for(later(event), 1)
                await job.wait(event)
            """,
            id="helper-as-a-slow-task",
        ),
        pytest.param(
            """
            import asyncio
            import pytest
            from app import limit
            async def test_limit():
                with pytest.raises(TimeoutError):
                    async with limit(0.01):
                        await asyncio.sleep(1)
            """,
            id="interrupted-by-the-expected-error",
        ),
        pytest.param(
            """
            async def test_job(job, sleep):
                await sleep(0.01)
            """,
            id="injected-sleep",
        ),
        pytest.param(
            """
            import trio
            async def test_job(autojump_clock):
                await trio.sleep(5)
            """,
            id="virtual-clock",
        ),
        pytest.param(
            """
            import trio
            async def settle():
                await trio.sleep(1)
            async def test_job(job, autojump_clock):
                await settle()
            """,
            id="helper-under-a-virtual-clock",
        ),
    ],
)
def test_yields_and_slow_fakes_are_not_real_time_waits(
    tmp_path: Path, source: str
) -> None:
    assert timing_findings(tmp_path, source) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """
            import asyncio
            async def test_job(job):
                while not job.done:
                    await asyncio.sleep(0.01)
            """,
            id="while-condition",
        ),
        pytest.param(
            """
            from time import sleep as pause
            def test_job(events):
                while len(events) < 2:
                    pause(0.05)
            """,
            id="import-alias",
        ),
        pytest.param(
            """
            import anyio
            async def test_job(job):
                while True:
                    if job.done:
                        break
                    await anyio.sleep(0.1)
            """,
            id="endless-loop-with-conditional-break",
        ),
        pytest.param(
            """
            import trio
            async def eventually(predicate):
                for _ in range(500):
                    if predicate():
                        return
                    await trio.sleep(0.01)
                raise AssertionError
            async def test_job(job):
                await eventually(job.is_done)
            """,
            id="bounded-loop-in-a-helper",
        ),
        pytest.param(
            """
            import time
            import pytest
            @pytest.fixture
            def server():
                process = start()
                for _ in range(50):
                    try:
                        connect(process)
                        break
                    except OSError:
                        time.sleep(0.1)
                yield process
            """,
            id="connection-retry-in-a-fixture",
        ),
        pytest.param(
            """
            import time
            def test_job(job):
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if job.done:
                        break
                    time.sleep(0.1)
            """,
            id="deadline-loop-with-conditional-break",
        ),
        pytest.param(
            """
            import asyncio
            def test_job(job):
                async def scenario():
                    while not job.done:
                        await asyncio.sleep(0.01)
                asyncio.run(scenario())
            """,
            id="scenario-the-test-runs",
        ),
        pytest.param(
            """
            import asyncio
            async def test_job(job):
                while not job.done:
                    for _ in range(3):
                        await asyncio.sleep(0.01)
            """,
            id="fixed-loop-inside-a-waiting-loop",
        ),
    ],
)
def test_sleeps_in_loops_that_wait_for_a_state_are_not_real_time_waits(
    tmp_path: Path, source: str
) -> None:
    assert timing_findings(tmp_path, source) == []


def test_a_sleep_after_a_waiting_loop_is_a_real_time_wait(tmp_path: Path) -> None:
    source = """
        import asyncio
        async def test_job(job):
            while not job.done:
                await asyncio.sleep(0.01)
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.03)
    """

    [finding] = timing_findings(tmp_path, source)

    assert (finding.code, finding.line) == ("tests/real-time-wait", 6)


def test_sleeps_in_production_code_are_not_a_test_finding(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "app/jobs.py": """
                import time
                def wait(job):
                    time.sleep(0.01)
            """
        },
    )

    assert timing_findings(tmp_path, "def test_job(): ...\n") == []


@pytest.mark.parametrize(
    ("source", "line", "expected"),
    [
        pytest.param(
            """
            from time import perf_counter
            def test_job(job):
                start = perf_counter()
                job.run()
                assert perf_counter() - start < 1
            """,
            5,
            {
                "function": "test_job",
                "scope": "test",
                "clock": "time.perf_counter",
                "assertion": "perf_counter() - start < 1",
            },
            id="difference-in-the-assertion",
        ),
        pytest.param(
            """
            import time
            def test_job(job):
                start = time.monotonic()
                job.run()
                end = time.monotonic()
                elapsed_ms = round((end - start) * 1000)
                assert 100 <= elapsed_ms < 400, elapsed_ms
            """,
            7,
            {"clock": "time.monotonic"},
            id="named-duration",
        ),
        pytest.param(
            """
            import asyncio
            async def test_job(job):
                loop = asyncio.get_running_loop()
                start = loop.time()
                await job.run()
                assert loop.time() - start >= 0.15
            """,
            6,
            {"clock": "asyncio.AbstractEventLoop.time"},
            id="event-loop-clock",
        ),
        pytest.param(
            """
            import time
            import unittest
            class JobTest(unittest.TestCase):
                def test_job(self):
                    start = time.time()
                    self.assertLess(time.time() - start, 1)
            """,
            6,
            {"function": "JobTest.test_job", "clock": "time.time"},
            id="unittest-assertion",
        ),
        pytest.param(
            """
            from datetime import datetime
            def test_job(job):
                start = datetime.now()
                job.run()
                assert (datetime.now() - start).total_seconds() < 1
            """,
            5,
            {"clock": "datetime.datetime.now"},
            id="datetime",
        ),
        pytest.param(
            """
            from time import monotonic
            async def measure(job):
                started = monotonic()
                await job.run()
                return monotonic() - started
            async def test_job(job):
                assert await measure(job) < 0.3
            """,
            7,
            {"function": "test_job", "clock": "time.monotonic"},
            id="measuring-helper",
        ),
        pytest.param(
            """
            import asyncio
            from time import monotonic
            def test_job(job):
                async def scenario():
                    started = monotonic()
                    await job.run()
                    assert monotonic() - started < 0.3
                asyncio.run(scenario())
            """,
            7,
            {"function": "scenario", "scope": "helper"},
            id="scenario-the-test-runs",
        ),
    ],
)
def test_assertions_on_measured_run_time_are_reported(
    tmp_path: Path, source: str, line: int, expected: dict[str, str]
) -> None:
    [finding] = timing_findings(tmp_path, source, ("tests/elapsed-time-assertion",))

    assert (finding.code, finding.line) == ("tests/elapsed-time-assertion", line)
    assert finding.severity.value == "warning"
    assert finding.expected is not None
    assert {key: finding.expected[key] for key in expected} == expected


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """
            from time import monotonic
            def test_job(job):
                deadline = monotonic() + 5
                job.run()
                assert monotonic() < deadline
                assert deadline - monotonic() > 0
            """,
            id="deadline",
        ),
        pytest.param(
            """
            from time import monotonic
            def test_job(job):
                before = monotonic()
                job.run()
                assert before <= job.started_at <= monotonic()
                assert monotonic() - job.started_at < 5
            """,
            id="recorded-timestamp",
        ),
        pytest.param(
            """
            def test_job(clock, job):
                start = clock.now()
                job.run()
                assert clock.now() - start == 5
                assert job.elapsed == 5
            """,
            id="injected-clock",
        ),
        pytest.param(
            """
            from time import perf_counter
            def test_job(job, start):
                start = perf_counter()
                start = job.started_at
                assert perf_counter() - start < 1
            """,
            id="rebound-start",
        ),
        pytest.param(
            """
            import time
            from unittest.mock import patch
            def test_job(job):
                with patch("time.perf_counter", side_effect=[0.0, 1.0]):
                    start = time.perf_counter()
                    assert time.perf_counter() - start == 1.0
            """,
            id="replaced-clock",
        ),
        pytest.param(
            """
            import time
            from freezegun import freeze_time
            @freeze_time("2026-01-01")
            def test_job(job):
                start = time.time()
                job.run()
                assert time.time() - start == 0
            """,
            id="frozen-clock",
        ),
        pytest.param(
            """
            from time import perf_counter
            def test_job(job):
                start = perf_counter()
                job.run()
                print(perf_counter() - start)
                assert job.calls == 1
            """,
            id="measured-but-not-asserted",
        ),
    ],
)
def test_deadlines_and_controlled_clocks_are_not_elapsed_time(
    tmp_path: Path, source: str
) -> None:
    assert timing_findings(tmp_path, source, ("tests/elapsed-time-assertion",)) == []


def polling_findings(
    root: Path, source: str, entry: str = "{severity: error, polling_loops: true}"
) -> list[Violation]:
    write_project(
        root,
        {
            "smelt.yml": (
                "version: 3\n"
                "project: {root_packages: [app], test_roots: [tests]}\n"
                "tests: {timeout_helpers: [tests.timing.deadline]}\n"
                f"rules: {{tests/unbounded-wait: {entry}}}\n"
            ),
            "app/__init__.py": "",
            "tests/test_batches.py": dedent(source),
        },
    )
    return violations(root)


BATCH_LOOP = """\
import asyncio

async def test_batch_writes_both_rows(batch):
    while not batch.finished:
        await asyncio.sleep(0)

    assert batch.rows_written == 2
"""


def test_polling_loop_without_a_deadline_is_reported_at_the_loop(
    tmp_path: Path,
) -> None:
    [finding] = polling_findings(tmp_path, BATCH_LOOP)

    assert (finding.code, finding.line) == ("tests/unbounded-wait", 4)
    assert finding.severity is Severity.ERROR
    assert finding.message == (
        "test_batch_writes_both_rows yields while waiting for a state change "
        "without a visible local deadline"
    )
    assert finding.expected == {
        "test": "test_batch_writes_both_rows",
        "kind": "polling-loop",
        "operation": "asyncio.sleep",
        "provenance": "import",
        "yield_location": {"line": 5, "column": 15},
    }


@pytest.mark.parametrize(
    ("entry", "lines"),
    [
        pytest.param("warning", [], id="plain-severity"),
        pytest.param("{severity: warning, polling_loops: false}", [], id="false"),
        pytest.param("{polling_loops: true}", [4], id="parameter-only"),
        pytest.param("{severity: 'off', polling_loops: true}", [], id="off"),
    ],
)
def test_polling_loops_are_reviewed_only_when_enabled(
    tmp_path: Path, entry: str, lines: list[int]
) -> None:
    found = polling_findings(tmp_path, BATCH_LOOP, entry)

    assert [finding.line for finding in found] == lines


@pytest.mark.parametrize(
    "loop",
    [
        pytest.param("while not done: await asyncio.sleep(0)", id="flag"),
        pytest.param("while job.state != 'done': await sleep(0)", id="constant"),
        pytest.param("while job.error is None: await asyncio.sleep(0.0)", id="none"),
        pytest.param(
            "while job.state is not State.DONE: await aio.sleep(0)", id="enum"
        ),
        pytest.param("while len(job.events) < 2: await asyncio.sleep(0)", id="length"),
        pytest.param(
            "while 'done' not in job.log: await asyncio.sleep(0)", id="member"
        ),
        pytest.param("while not jobs[0].done: await asyncio.sleep(delay=0)", id="item"),
        pytest.param("while job.busy or not job.done: await sleep(0)", id="combined"),
    ],
)
def test_polling_loop_recognizes_state_reads(tmp_path: Path, loop: str) -> None:
    source = (
        "import asyncio\nimport asyncio as aio\nfrom asyncio import sleep\n"
        "from app import State\n"
        f"async def test_job(job, jobs, done):\n    {loop}\n    assert job.result\n"
    )

    assert [finding.line for finding in polling_findings(tmp_path, source)] == [6]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("await asyncio.sleep(0)", id="standalone-yield"),
        pytest.param("while not job.done: await asyncio.sleep(0.01)", id="real-sleep"),
        pytest.param("while not job.done: await asyncio.sleep(pause)", id="unknown"),
        pytest.param("for _ in range(5): await asyncio.sleep(0)", id="finite-loop"),
        pytest.param(
            "tries = 0\nwhile tries < 5:\n    tries += 1\n    await asyncio.sleep(0)",
            id="finite-retry",
        ),
        pytest.param("while True: await asyncio.sleep(0)", id="endless"),
        pytest.param(
            "while not job.done:\n    if job.failed: break\n    await asyncio.sleep(0)",
            id="other-exit",
        ),
        pytest.param(
            "while not job.done:\n    await asyncio.sleep(0)\nelse:\n    job.log()",
            id="else",
        ),
        pytest.param(
            "while monotonic() < job.deadline: await asyncio.sleep(0)", id="clock"
        ),
        pytest.param(
            "while job.now < job.deadline: await asyncio.sleep(0)", id="order"
        ),
        pytest.param("while not job.poll(): await asyncio.sleep(0)", id="call"),
        pytest.param("while next(steps, None): await asyncio.sleep(0)", id="iterator"),
        pytest.param("while (step := job.step): await asyncio.sleep(0)", id="walrus"),
        pytest.param(
            "async def worker():\n    while not job.done: await asyncio.sleep(0)\njob.use(worker)",
            id="nested-worker",
        ),
        pytest.param(
            "async with asyncio.timeout(1):\n    while not job.done: await asyncio.sleep(0)",
            id="timeout",
        ),
        pytest.param(
            "async with deadline(1):\n    while not job.done: await asyncio.sleep(0)",
            id="configured-helper",
        ),
    ],
)
def test_other_yields_and_bounded_polling_are_allowed(
    tmp_path: Path, body: str
) -> None:
    source = (
        "import asyncio\nfrom time import monotonic\nfrom tests.timing import deadline\n"
        "async def test_job(job, pause, steps):\n"
        f"{indent(body, '    ')}\n    assert job.result\n"
    )

    assert polling_findings(tmp_path, source) == []


def test_polling_loop_ignores_a_shadowed_sleep(tmp_path: Path) -> None:
    source = BATCH_LOOP.replace("import asyncio", "from app import clock as asyncio")

    assert polling_findings(tmp_path, source) == []


@pytest.mark.parametrize(
    ("guard", "line"),
    [
        pytest.param(
            "async with asyncio.timeout(1):\n    await job.start()\n"
            "while not job.done: await asyncio.sleep(0)",
            5,
            id="earlier-timeout",
        ),
        pytest.param(
            "async with asyncio.timeout(None):\n"
            "    while not job.done: await asyncio.sleep(0)",
            4,
            id="timeout-without-deadline",
        ),
    ],
)
def test_timeout_must_bound_the_polling_loop(
    tmp_path: Path, guard: str, line: int
) -> None:
    source = (
        "import asyncio\nasync def test_job(job):\n"
        f"{indent(guard, '    ')}\n    assert job.result\n"
    )

    assert [finding.line for finding in polling_findings(tmp_path, source)] == [line]


@pytest.mark.parametrize(
    ("call", "lines"),
    [
        pytest.param("await until_done(job)", [3], id="awaited"),
        pytest.param("await asyncio.wait_for(until_done(job), 1)", [], id="wait-for"),
        pytest.param(
            "async with asyncio.timeout(1):\n        await until_done(job)",
            [],
            id="timeout",
        ),
    ],
)
def test_polling_helper_is_bounded_by_its_caller(
    tmp_path: Path, call: str, lines: list[int]
) -> None:
    source = (
        "import asyncio\nasync def until_done(job):\n"
        "    while not job.done:\n        await asyncio.sleep(0)\n"
        f"async def test_job(job):\n    {call}\n    assert job.result\n"
    )

    found = polling_findings(tmp_path, source)

    assert [finding.line for finding in found] == lines
    for finding in found:
        assert finding.expected is not None
        assert finding.expected["helper"] == {
            "name": "until_done",
            "call_line": 6,
            "definition_line": 2,
            "call_lines": [6],
        }
        assert finding.expected["operation_location"] == {"line": 3, "column": 5}
        assert finding.expected["yield_location"] == {"line": 4, "column": 15}


MARKED_TEST = """\
async def test_job(job):
    ready = asyncio.Event()
    await ready.wait()
    await until_done(job)
    assert job.result
"""


def module_waiting_directly_and_in_helper(marked: str) -> str:
    test = marked.format(test=MARKED_TEST, method=indent(MARKED_TEST, "    "))
    return (
        "import asyncio\nimport subprocess\nimport app\nimport pytest\n"
        "from pytest import mark\nfrom tests.timing import deadline, retry\n"
        "LIMIT = 5\n"
        "async def until_done(job):\n"
        "    while not job.done:\n        await asyncio.sleep(0)\n"
        f"    subprocess.run(job.command)\n{test}"
    )


def operation(finding: Violation) -> object:
    assert finding.expected is not None
    return finding.expected["operation"]


@pytest.mark.parametrize(
    "marked",
    [
        pytest.param("@pytest.mark.timeout(5)\n{test}", id="function"),
        pytest.param("@pytest.mark.timeout(timeout=5)\n{test}", id="keyword"),
        pytest.param("@pytest.mark.timeout(LIMIT)\n{test}", id="named-limit"),
        pytest.param("@pytest.mark.slow\n@mark.timeout(5)\n{test}", id="among-others"),
        pytest.param("pytestmark = pytest.mark.timeout(5)\n{test}", id="module"),
        pytest.param(
            "pytestmark = [pytest.mark.slow, pytest.mark.timeout(5)]\n{test}",
            id="module-list",
        ),
        pytest.param(
            "@pytest.mark.timeout(5)\nclass TestJob:\n{method}", id="class-decorator"
        ),
        pytest.param(
            "class TestJob:\n    pytestmark = pytest.mark.timeout(5)\n{method}",
            id="class-attribute",
        ),
    ],
)
def test_timeout_mark_bounds_every_wait_of_the_test(
    tmp_path: Path, marked: str
) -> None:
    assert (
        polling_findings(tmp_path, module_waiting_directly_and_in_helper(marked)) == []
    )


@pytest.mark.parametrize(
    "marked",
    [
        pytest.param("{test}", id="unmarked"),
        pytest.param("@pytest.mark.timeout(0)\n{test}", id="disabled"),
        pytest.param("@pytest.mark.timeout(None)\n{test}", id="none"),
        pytest.param("@pytest.mark.timeout\n{test}", id="without-limit"),
        pytest.param("@pytest.mark.slow(5)\n{test}", id="other-mark"),
        pytest.param("@app.mark.timeout(5)\n{test}", id="other-library"),
        pytest.param(
            "pytestmark = pytest.mark.timeout(5)\n@pytest.mark.timeout(0)\n{test}",
            id="disabled-for-this-test",
        ),
        pytest.param(
            "@pytest.mark.timeout(5)\n@pytest.mark.timeout(0)\n{test}",
            id="nearest-decorator-wins",
        ),
        pytest.param(
            "class TestOther:\n    pytestmark = pytest.mark.timeout(5)\n{test}",
            id="mark-of-another-class",
        ),
    ],
)
def test_waits_stay_reported_without_an_effective_timeout_mark(
    tmp_path: Path, marked: str
) -> None:
    found = polling_findings(tmp_path, module_waiting_directly_and_in_helper(marked))

    assert [operation(finding) for finding in found] == [
        "asyncio.sleep",
        "subprocess.run",
        "asyncio.Event.wait",
    ]


@pytest.mark.parametrize(
    ("decorator", "operations"),
    [
        pytest.param("@deadline", ["subprocess.run"], id="bare"),
        pytest.param("@deadline(5)", ["subprocess.run"], id="called"),
        pytest.param(
            "@retry(5)",
            ["asyncio.sleep", "subprocess.run", "asyncio.Event.wait"],
            id="not-configured",
        ),
    ],
)
def test_configured_decorator_bounds_async_waits_only(
    tmp_path: Path, decorator: str, operations: list[str]
) -> None:
    found = polling_findings(
        tmp_path, module_waiting_directly_and_in_helper(f"{decorator}\n{{test}}")
    )

    assert [operation(finding) for finding in found] == operations


@pytest.mark.parametrize(
    ("entry", "instruction"),
    [
        pytest.param(
            "warning", "Bound every wait in tests with a timeout", id="default"
        ),
        pytest.param(
            "{polling_loops: true}",
            "Bound every wait in tests with a timeout, including loops that only yield until a state changes",
            id="polling-loops",
        ),
    ],
)
def test_wait_guide_describes_the_enabled_review(
    tmp_path: Path, entry: str, instruction: str
) -> None:
    polling_findings(tmp_path, BATCH_LOOP, entry)
    loaded = load_config(tmp_path / "smelt.yml")
    context = project_context(loaded)
    target = resolve_guide_target(context, "tests/test_batches.py")

    entries = build_guide(context, target, loaded).entries

    assert {item.code: item.instruction for item in entries} == {
        "tests/unbounded-wait": instruction
    }
