from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.diagnostics.violation import Severity
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

POLICY = """
    version: 2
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
        ("TST018", 3),
        ("TST018", 12),
        ("TST018", 30),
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
        "version: 2\nproject: {root_packages: [app]}\n",
    )
    assert violations(root) == []
    root = _project(
        tmp_path,
        source.format(
            suppression="  # smelt: ignore[TST018] -- Stops the server of this scenario."
        ),
    )
    assert violations(root) == []
