from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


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
