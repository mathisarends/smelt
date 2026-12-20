from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.diagnostics.violation import Severity
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

POLICY = """
    version: 3
    project:
      root_packages: [app]
    rules:
      tests/inline-cleanup: hint
    """


def _project(tmp_path: Path, tests: str, policy: str = POLICY) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": policy,
            "app/__init__.py": "",
            "tests/test_server.py": tests,
        },
    )


def test_reports_each_test_that_cleans_up_in_a_finally_block(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        def test_upload(tmp_path):
            server = start_server(tmp_path)
            try:
                assert upload(server.url).ok
            finally:
                server.stop()


        async def test_stream(tmp_path):
            async with connect() as client:
                task = spawn(client)
                try:
                    assert await client.read() == b"ok"
                except TimeoutError:
                    raise AssertionError("no data") from None
                finally:
                    task.cancel()
                    await task
            previous = settings.mode
            try:
                settings.mode = "strict"
                assert load().strict
            finally:
                settings.mode = previous


        class TestServer:
            def test_restart(self):
                server = start_server()
                try:
                    try:
                        server.restart()
                    finally:
                        server.flush()
                    assert server.running
                finally:
                    server.stop()
        """,
    )

    found = violations(root)

    assert [(item.code, item.line) for item in found] == [
        ("tests/inline-cleanup", 3),
        ("tests/inline-cleanup", 12),
        ("tests/inline-cleanup", 30),
    ]
    assert found[0].severity is Severity.HINT
    assert found[0].message == "test_upload cleans up in its own finally block"
    assert found[0].expected == {
        "test": "test_upload",
        "cleanups": [{"line": 3, "cleanup_line": 6, "statements": 1}],
    }
    assert found[1].expected is not None
    assert found[1].expected["cleanups"] == [
        {"line": 12, "cleanup_line": 17, "statements": 2},
        {"line": 20, "cleanup_line": 24, "statements": 1},
    ]
    assert found[2].expected is not None
    assert found[2].expected["cleanups"] == [
        {"line": 30, "cleanup_line": 37, "statements": 1}
    ]


def test_keeps_fixtures_helpers_and_checking_finally_blocks(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        import pytest


        @pytest.fixture
        def server(tmp_path):
            running = start_server(tmp_path)
            try:
                yield running
            finally:
                running.stop()


        def run_with_server(action):
            server = start_server()
            try:
                return action(server)
            finally:
                server.stop()


        def test_fixture(server):
            assert upload(server.url).ok


        def test_error_is_handled():
            try:
                fail()
            except ValueError as error:
                assert "reason" in str(error)


        def test_finally_checks(recorder):
            try:
                fail(recorder)
            finally:
                assert recorder.closed


        def test_finally_checks_conditionally(recorder):
            try:
                fail(recorder)
            finally:
                if recorder.has_events():
                    assert recorder.closed


        def test_placeholder():
            try:
                assert run()
            finally:
                pass


        def test_nested_helper():
            def guarded():
                try:
                    return run()
                finally:
                    release()

            assert guarded()
        """,
    )
    assert violations(root) == []


def test_inline_cleanup_review_is_opt_in_and_suppressible(tmp_path: Path) -> None:
    source = """
        def test_upload():
            server = start_server()
            try:{suppression}
                assert upload(server.url).ok
            finally:
                server.stop()
        """
    root = _project(
        tmp_path,
        source.format(suppression=""),
        "version: 3\nproject: {root_packages: [app]}\n",
    )
    assert violations(root) == []
    root = _project(
        tmp_path,
        source.format(
            suppression="  # smelt: ignore[tests/inline-cleanup] -- Stops the server of this scenario."
        ),
    )
    assert violations(root) == []


def _frames(count: int) -> str:
    return "".join(
        f"async def test_stream_{n}():\n"
        f"    server{n} = await start_server()\n"
        "    try:\n"
        f"        assert await server{n}.read()\n"
        "    finally:\n"
        f"        await server{n}.close()\n"
        for n in range(count)
    )


def test_repeated_cleanup_groups_local_resources_at_the_first_test(
    tmp_path: Path,
) -> None:
    config = "version: 3\nproject: {root_packages: [app]}\nrules: {tests/inline-cleanup: {repeated_cleanup: {}}}\n"
    root = _project(tmp_path, _frames(3), config)
    [found] = violations(root)
    assert (found.code, found.line, found.severity) == (
        "tests/inline-cleanup",
        1,
        Severity.HINT,
    )
    assert found.expected is not None
    [group] = found.expected["groups"]
    assert group["factory"] == "start_server"
    assert group["method"] == "close"
    assert group["locations"] == [
        {"test": "test_stream_0", "line": 1},
        {"test": "test_stream_1", "line": 7},
        {"test": "test_stream_2", "line": 13},
    ]


@pytest.mark.parametrize(
    "neighbor",
    [
        pytest.param("", id="no-neighbor"),
        pytest.param(
            "async def test_fixture(server):\n    try: assert server.ready\n    finally: await server.close()\n",
            id="fixture-cleanup",
        ),
        pytest.param(
            _frames(1)
            .replace("stream_0", "different")
            .replace("start_server", "open_socket"),
            id="different-resource",
        ),
        pytest.param(
            "async def test_lifecycle():\n    server = await start_server()\n    try: await server.read()\n    finally: await server.close()\n    assert server.closed\n",
            id="post-cleanup-assertion",
        ),
        pytest.param(
            "async def test_assertion():\n    server = await start_server()\n    try: await server.read()\n    finally: assert await server.close()\n",
            id="cleanup-assertion",
        ),
        pytest.param(
            "async def test_handled():\n    server = await start_server()\n    try: await server.read()\n    except TimeoutError: pass\n    finally: await server.close()\n",
            id="handled-error",
        ),
        pytest.param(
            "async def test_rebound():\n    server = await start_server()\n    try: server = other\n    finally: await server.close()\n",
            id="reassigned-resource",
        ),
        pytest.param(
            "async def test_cancel():\n    server = await start_server()\n    try: await server.read()\n    finally:\n        server.cancel()\n        await server\n",
            id="task-cancellation",
        ),
    ],
)
def test_two_frames_and_unrelated_cleanup_stay_quiet(
    tmp_path: Path, neighbor: str
) -> None:
    config = POLICY.replace(
        "hint", "{severity: hint, repeated_cleanup: {min_tests: 3}}"
    )
    assert violations(_project(tmp_path, _frames(2) + neighbor, config)) == []


def test_repeated_cleanup_threshold_and_explicit_off(tmp_path: Path) -> None:
    config = POLICY.replace(
        "hint", "{severity: hint, repeated_cleanup: {min_tests: 2}}"
    )
    root = _project(tmp_path, _frames(2), config)
    [found] = violations(root)
    assert (
        found.message
        == "2 tests release start_server() with close() in their own finally blocks"
    )
    write_project(root, {"smelt.yml": config.replace("hint", "off")})
    assert violations(root) == []
