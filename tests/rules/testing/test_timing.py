from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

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
SLEEP_RULES = ("tests/polling-loop", "tests/real-time-wait")


def timing_findings(
    root: Path, source: str, rules: tuple[str, ...] = ("tests/polling-loop",)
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
                while not job.done:
                    await asyncio.sleep(0.01)
            """,
            3,
            {
                "function": "test_job",
                "scope": "test",
                "loop": "while",
                "condition": "not job.done",
                "operation": "asyncio.sleep",
                "interval": "0.01",
            },
            id="while-condition",
        ),
        pytest.param(
            """
            from time import sleep as pause
            def test_job(events):
                while len(events) < 2:
                    pause(0.05)
            """,
            3,
            {"condition": "len(events) < 2", "operation": "time.sleep"},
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
            3,
            {"loop": "while", "condition": None, "operation": "anyio.sleep"},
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
            """,
            3,
            {"function": "eventually", "scope": "helper", "loop": "for"},
            id="bounded-loop-in-a-shared-helper",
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
            6,
            {"function": "server", "scope": "fixture", "loop": "for"},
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
            4,
            {"condition": "time.monotonic() < deadline"},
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
            4,
            {"function": "scenario", "scope": "helper"},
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
            3,
            {"loop": "while"},
            id="fixed-loop-inside-a-polling-loop",
        ),
    ],
)
def test_loops_that_sleep_until_a_state_changes_are_reported_once(
    tmp_path: Path, source: str, line: int, expected: dict[str, str | None]
) -> None:
    [finding] = timing_findings(tmp_path, source)

    assert (finding.code, finding.path, finding.line) == (
        "tests/polling-loop",
        "tests/test_jobs.py",
        line,
    )
    assert finding.severity.value == "warning"
    assert finding.expected is not None
    assert {key: finding.expected[key] for key in expected} == expected


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """
            import asyncio
            async def test_job(job):
                for _ in range(3):
                    job.press()
                    await asyncio.sleep(0.01)
            """,
            id="fixed-count",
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
            id="counter",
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
            id="fixed-duration",
        ),
        pytest.param(
            """
            import asyncio
            async def test_job(job):
                while not job.done:
                    await asyncio.sleep(0)
            """,
            id="event-loop-yield",
        ),
        pytest.param(
            """
            def test_job(queue):
                while not queue.empty():
                    queue.get_nowait()
            """,
            id="no-sleep",
        ),
        pytest.param(
            """
            import asyncio
            async def test_job(stream, items):
                async for event in stream:
                    if event.last:
                        break
                    await asyncio.sleep(0.01)
                for item in items:
                    if item.last:
                        break
                    await asyncio.sleep(0.01)
            """,
            id="iteration-over-data",
        ),
        pytest.param(
            """
            import asyncio
            async def test_job(runner):
                async def worker(stop):
                    while not stop.is_set():
                        await asyncio.sleep(0.01)
                await runner.run(worker)
            """,
            id="callback-handed-to-the-subject",
        ),
        pytest.param(
            """
            import asyncio
            class SlowWorker:
                async def run(self):
                    while not self.stopped:
                        await asyncio.sleep(0.01)
            """,
            id="method-of-a-fake",
        ),
        pytest.param(
            """
            async def test_job(job, sleep):
                while not job.done:
                    await sleep(0.01)
            """,
            id="injected-sleep",
        ),
        pytest.param(
            """
            import trio
            async def test_job(job, autojump_clock):
                while not job.done:
                    await trio.sleep(1)
            """,
            id="virtual-clock",
        ),
        pytest.param(
            """
            import trio
            async def eventually(predicate):
                while not predicate():
                    await trio.sleep(1)
            async def test_job(job, autojump_clock):
                await eventually(job.is_done)
            """,
            id="helper-under-a-virtual-clock",
        ),
    ],
)
def test_loops_without_a_polled_state_are_not_polling(
    tmp_path: Path, source: str
) -> None:
    assert timing_findings(tmp_path, source) == []


def test_polling_in_production_code_is_not_a_test_finding(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "app/jobs.py": """
                import time
                def wait(job):
                    while not job.done:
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
    ],
)
def test_sleeps_in_tests_and_fixtures_are_real_time_waits(
    tmp_path: Path, source: str, line: int, expected: dict[str, str]
) -> None:
    [finding] = timing_findings(tmp_path, source, SLEEP_RULES)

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
            import trio
            async def test_job(autojump_clock):
                await trio.sleep(5)
            """,
            id="virtual-clock",
        ),
    ],
)
def test_yields_and_slow_fakes_are_not_real_time_waits(
    tmp_path: Path, source: str
) -> None:
    assert timing_findings(tmp_path, source, SLEEP_RULES) == []


@pytest.mark.parametrize("rules", [SLEEP_RULES, SLEEP_RULES[::-1]])
def test_a_polling_loop_is_not_also_a_real_time_wait(
    tmp_path: Path, rules: tuple[str, ...]
) -> None:
    source = """
        import asyncio
        async def test_job(job):
            while not job.done:
                await asyncio.sleep(0.01)
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.03)
    """

    found = timing_findings(tmp_path, source, rules)

    assert sorted((finding.code, finding.line) for finding in found) == [
        ("tests/polling-loop", 3),
        ("tests/real-time-wait", 6),
    ]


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
