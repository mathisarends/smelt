from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


def test_membership_comparisons_hide_observed_values(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_export.py": (
                "from builtins import any as contains\n"
                "def test_export(paths, records, expected):\n"
                "    assert any(p.suffix == '.csv' for p in paths)\n"
                "    assert not contains(r['key'] == expected for r in records)\n"
            ),
        },
    )
    assert violations(root) == []
    found = violations(root, CheckOptions(select=("tests/opaque-assertion",)))
    assert [(v.line, v.expected) for v in found] == [
        (3, {"test": "test_export", "kind": "any"}),
        (4, {"test": "test_export", "kind": "not_any"}),
    ]
    assert "'key'" not in str(found)


def test_opaque_assertion_leaves_other_contracts_alone(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_export.py": (
                "def test_export(paths):\n"
                "    assert '.csv' in [p.suffix for p in paths]\n"
                "    assert any(p.suffix == '.csv' for p in paths), 'No CSV'\n"
                "    assert any(p.suffix == '.csv' for p in paths if p.ready)\n"
                "    assert any(p.name == p.suffix for p in paths)\n"
                "    assert any(p.name == expected() for p in paths)\n"
                "    assert any(p.name == 'a' for p in read_stream())\n"
                "    assert any(p.name == 'a' for group in paths for p in group)\n"
                "    assert any(p[key] == 'a' for p in paths)\n"
                "    assert any(p.name != 'a' for p in paths)\n"
                "    assert any(p.name == 'a' for p in (f for f in paths))\n"
                "def test_stream():\n"
                "    paths = read_stream()\n"
                "    assert any(p.name == 'a' for p in paths), 'No matching path'\n"
                "async def test_async(paths):\n"
                "    assert any(p.name == 'a' async for p in paths)\n"
                "def test_shadowed(any, paths):\n"
                "    assert any(p.suffix == '.csv' for p in paths)\n"
                "def test_universal(paths):\n"
                "    assert all(p.suffix == '.csv' for p in paths)\n"
            ),
            "tests/test_shadowed.py": (
                "def test_export(paths):\n"
                "    assert any(p.suffix == '.csv' for p in paths)\n"
                "def any(values): return next(values)\n"
            ),
        },
    )
    options = CheckOptions(select=("tests/opaque-assertion", "tests/vacuous-assertion"))
    assert [v.code for v in violations(root, options)] == ["tests/vacuous-assertion"]


@pytest.mark.parametrize(
    ("body", "kinds"),
    [
        ("if result.ready:\n    assert result.value == 42", ["if"]),
        ("if result.ready:\n    pass\nelse:\n    assert result.value == 42", ["if"]),
        (
            "match result.kind:\n    case 'ready':\n        assert result.value == 42",
            ["match"],
        ),
        (
            "if result.ready:\n    assert result.value == 42\nelse:\n    pytest.fail('not ready')",
            [],
        ),
        (
            "if not result.ready:\n    pytest.skip('backend unavailable')\nelse:\n    assert result.value == 42",
            [],
        ),
        (
            "match result.kind:\n    case 'ready':\n        assert result.value == 42"
            "\n    case _:\n        pytest.skip('backend unavailable')",
            [],
        ),
        (
            "if result.ready:\n    assert result.value == 42\nelse:\n    assert result.error",
            [],
        ),
        (
            "match result.kind:\n    case 'ready':\n        assert result.value == 42\n    case _:\n        assert result.error",
            [],
        ),
        (
            "if result.ready:\n    assert result.value == 42\nassert result.kind == 'ready'",
            [],
        ),
        ("if sys.platform == 'linux':\n    assert result.value == 42", []),
        ("if case:\n    assert result.value == 42", []),
        ("if case and result.ready:\n    assert result.value == 42", ["if"]),
        ("case = result.ready\nif case:\n    assert result.value == 42", ["if"]),
    ],
)
def test_conditional_outcomes_review_only_skippable_evidence(
    tmp_path: Path, body: str, kinds: list[str]
) -> None:
    source = (
        "import pytest\nimport sys\n\n"
        "@pytest.mark.parametrize('case', [True])\n"
        "def test_result(case):\n"
        + "\n".join(f"    {line}" for line in body.splitlines())
        + "\n"
    )
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_result.py": source,
        },
    )
    found = violations(root, CheckOptions(select=("tests/vacuous-assertion",)))
    assert [
        entry["kind"]
        for violation in found
        for entry in (violation.expected or {})["evidence"]
    ] == kinds


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (
            "from tests.support import verify\nasync def test_run():\n    await verify()\n",
            "imported-body-not-analyzed",
        ),
        (
            "def verify(): pass\ndef test_run():\n    verify()\n",
            "no-recognized-evidence-within-one-hop",
        ),
        (
            "async def verify():\n    assert result\ndef test_run():\n    verify()\n",
            "local-coroutine-not-recognized-as-executed",
        ),
        (
            "def verify():\n    try:\n        assert result\n    except Exception: pass\ndef test_run():\n    verify()\n",
            "helper-context-may-swallow-evidence",
        ),
        (
            "def verify(): assert result\ndef test_run():\n    try:\n        verify()\n    except Exception: pass\n",
            "caller-context-may-swallow-evidence",
        ),
    ],
)
def test_missing_outcome_explains_existing_helper_limits(
    tmp_path: Path, source: str, reason: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "tests/test_run.py": source,
        },
    )
    [finding] = violations(
        tmp_path, CheckOptions(select=("tests/missing-outcome-check",))
    )
    assert finding.expected is not None
    assert finding.expected["helper_review"][0]["reason"] == reason
    assert finding.expected["analysis_limits"]["helper_hops"] == 1


def test_configured_imported_assertion_helper_remains_an_explicit_contract(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\ntests: {assertion_helpers: [tests.support.verify]}\n",
            "app/__init__.py": "",
            "tests/test_run.py": "from tests.support import verify\nasync def test_run():\n    await verify()\n",
        },
    )
    assert (
        violations(tmp_path, CheckOptions(select=("tests/missing-outcome-check",)))
        == []
    )


@pytest.mark.parametrize(
    ("body", "flagged"),
    [
        pytest.param(
            "script = 'assert result == 1'\n    subprocess.run([sys.executable, '-c', script, str(path), '-O'], check=True)",
            False,
            id="argv-after-script",
        ),
        pytest.param(
            "subprocess.run([sys.executable, '-c', 'assert result', 'arg'])",
            True,
            id="unchecked-argv",
        ),
        pytest.param(
            "subprocess.run([sys.executable, '-c', 'assert result'], check=True, env={**{'PYTHONOPTIMIZE': '1'}})",
            True,
            id="expanded-environment",
        ),
        pytest.param(
            "subprocess.run([sys.executable, '-c', 'assert result'], check=True, env={key: '1'})",
            True,
            id="unknown-environment-key",
        ),
        pytest.param(
            "subprocess.run([sys.executable, '-I', '-c', 'assert result'], check=True, env={'PYTHONOPTIMIZE': '1'})",
            False,
            id="isolated",
        ),
        pytest.param(
            "subprocess.run([sys.executable, '-I', '-O', '-c', 'assert result'], check=True)",
            True,
            id="explicit-optimization",
        ),
        (
            "subprocess.run([sys.executable, '-c', 'assert result == 1'], check=True, timeout=1)",
            False,
        ),
        (
            "script = 'assert result == 1'\n    subprocess.check_call([sys.executable, '-P', '-c', script], timeout=1)",
            False,
        ),
        (
            "subprocess.check_output([sys.executable, '-c', 'assert result == 1'], timeout=1)",
            False,
        ),
        (
            "subprocess.run([sys.executable, '-c', 'assert result == 1'], timeout=1)",
            True,
        ),
        (
            "subprocess.run([sys.executable, '-c', 'assert True'], check=True, timeout=1)",
            True,
        ),
        (
            "subprocess.run([sys.executable, '-c', 'def unused():\\n    assert result == 1'], check=True, timeout=1)",
            True,
        ),
        (
            "subprocess.run([sys.executable, '-O', '-c', 'assert result == 1'], check=True, timeout=1)",
            True,
        ),
        (
            "subprocess.run([sys.executable, '-c', 'assert result == 1'], check=True, shell=True, timeout=1)",
            True,
        ),
        (
            "subprocess.run([sys.executable, '-c', 'assert result == 1'], check=True, env={'PYTHONOPTIMIZE': '1'}, timeout=1)",
            True,
        ),
        (
            "script = build_script()\n    subprocess.run([sys.executable, '-c', script], check=True, timeout=1)",
            True,
        ),
        (
            "subprocess = unknown\n    subprocess.run([sys.executable, '-c', 'assert result == 1'], check=True, timeout=1)",
            True,
        ),
        (
            "sys.executable = 'other'\n    subprocess.run([sys.executable, '-c', 'assert result == 1'], check=True, timeout=1)",
            True,
        ),
        (
            "try:\n        subprocess.run([sys.executable, '-c', 'assert result == 1'], check=True, timeout=1)\n    except subprocess.CalledProcessError:\n        pass",
            True,
        ),
        (
            "from subprocess import run as execute\n    from sys import executable as python\n    execute([python, '-c', 'assert result == 1'], check=True, timeout=1)",
            False,
        ),
    ],
)
def test_checked_inline_python_assertions_are_static_evidence(
    tmp_path: Path, body: str, flagged: bool
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {tests/missing-outcome-check: on}\n",
            "app/__init__.py": "",
            "tests/test_service.py": "import subprocess\nimport sys\ndef test_run():\n    "
            + body
            + "\n",
        },
    )
    found = violations(tmp_path)
    assert [finding.code for finding in found] == (
        ["tests/missing-outcome-check"] if flagged else []
    )


@pytest.mark.parametrize("observed", [0, 1])
def test_child_assertion_failure_is_observed_by_the_parent(
    tmp_path: Path, observed: int
) -> None:
    source = f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'assert {observed} == 1'], check=True, timeout=5)"
    child = tmp_path / "child_contract.py"
    child.write_text(source, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(child)], capture_output=True, timeout=10, check=False
    )
    assert (result.returncode == 0) is (observed == 1)
    assert (b"CalledProcessError" in result.stderr) is (observed == 0)


@pytest.mark.parametrize(
    ("body", "flagged"),
    [
        pytest.param(
            "try:\n        async def exercise():\n            assert result\n        asyncio.run(exercise())\n    finally:\n        cleanup()",
            False,
            id="helper-in-try-finally",
        ),
        pytest.param(
            "def verify(): assert result\n    try: verify()\n    finally: return",
            True,
            id="finally-returns",
        ),
        pytest.param(
            "async def run():\n        attempts = 0\n        def tick():\n            nonlocal attempts\n            attempts += 1\n        tick()\n        assert attempts == 1\n    asyncio.run(run())",
            False,
            id="nonlocal-counter",
        ),
        pytest.param(
            "def verify(): assert result\n    def replace():\n        nonlocal verify\n        verify = noop\n    replace()\n    verify()",
            True,
            id="nonlocal-replaces-helper",
        ),
        ("run()", True),
        ("assert True", True),
        ("mock.save.assert_called_once()", True),
        ("assert result.status == 'active'", False),
        ("assert result", False),
        ("with pytest.raises(ValueError):\n        run()", False),
        ("def helper():\n        assert result == 1", True),
        ("def helper():\n        with pytest.raises(ValueError): run()", True),
        ("manager = lambda: pytest.raises(ValueError)", True),
    ],
)
def test_outcome_evidence(tmp_path: Path, body: str, flagged: bool) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\nrules:\n  tests/missing-outcome-check: on\n",
            "app/__init__.py": "",
            "tests/test_service.py": "import pytest, asyncio\ndef test_run():\n    "
            + body
            + "\n",
        },
    )
    found = violations(tmp_path, CheckOptions(select=("tests/missing-outcome-check",)))
    assert bool(found) is flagged
    if found:
        assert found[0].line == 2


def test_assertion_helper_is_configurable_and_alias_aware(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\ntests:\n  assertion_helpers:\n  - tests.assertions.assert_user\nrules:\n  tests/missing-outcome-check: on\n",
            "app/__init__.py": "",
            "tests/test_service.py": "from tests.assertions import assert_user as verify\ndef test_run(): verify(user)",
        },
    )
    assert (
        violations(tmp_path, CheckOptions(select=("tests/missing-outcome-check",)))
        == []
    )


def test_event_observations_share_deadline_recognition(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\nrules:\n  tests/missing-outcome-check: on\n  tests/unbounded-wait: on\n",
            "app/__init__.py": "",
            "tests/test_events.py": """
                import asyncio
                async def test_wait_for():
                    event = asyncio.Event()
                    await asyncio.wait_for(event.wait(), timeout=1)
                async def test_context():
                    event = asyncio.Event()
                    async with asyncio.timeout(1):
                        await event.wait()
                async def test_unused_context():
                    event = asyncio.Event()
                    asyncio.timeout(1)
                    await event.wait()
            """,
        },
    )
    found = violations(tmp_path)
    assert {finding.code for finding in found} == {
        "tests/missing-outcome-check",
        "tests/unbounded-wait",
    }
    assert len(found) == 2
    assert all(
        finding.expected is not None
        and finding.expected["test"] == "test_unused_context"
        for finding in found
    )


def test_default_configuration_keeps_quality_rules_opt_in(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}",
            "app/__init__.py": "",
            "tests/test_service.py": "from app import _secret\nfrom unittest.mock import Mock, patch\ndef test_run():\n    patch('app.repo')\n    Mock()\n",
        },
    )
    assert violations(tmp_path) == []
    assert {v.code for v in violations(tmp_path, CheckOptions(select=("tests",)))} == {
        "tests/private-access",
        "tests/string-patch-target",
        "tests/missing-outcome-check",
    }


def test_vacuity_review_is_separate_from_missing_outcomes_and_honors_exclusion(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\ntests:\n  quality_exclude:\n  - tests/excluded/**\nrules:\n  tests/missing-outcome-check: on\n  tests/vacuous-assertion: on\n",
            "app/__init__.py": "",
            "tests/test_codegen.py": "def test_codegen():\n    for name, content in generate().items():\n        assert committed[name] == content",
            "tests/excluded/test_codegen.py": "def test_codegen():\n    assert all(generate())",
        },
    )
    [finding] = violations(tmp_path)
    assert finding.code == "tests/vacuous-assertion"
    assert finding.expected is not None
    assert finding.expected["evidence"] == [{"line": 2, "kind": "loop"}]


def test_typed_conftest_mock_fixture_can_express_an_adapter_contract(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\nrules:\n  tests/missing-outcome-check: on\n",
            "app/__init__.py": "",
            "tests/conftest.py": "import pytest\nfrom unittest.mock import AsyncMock\n@pytest.fixture\ndef transport() -> AsyncMock: return AsyncMock()",
            "tests/test_adapter.py": "async def test_adapter(transport):\n    await navigate(transport)\n    transport.assert_awaited_once_with('Page.navigate', url='https://example.test')",
        },
    )
    assert violations(tmp_path) == []


@pytest.mark.parametrize(
    "complete_comparison", [False, True], ids=["output-loop", "complete-mapping"]
)
@pytest.mark.parametrize(
    "empty_output", [False, True], ids=["real-output", "empty-mutation"]
)
def test_codegen_review_is_backed_by_an_executed_empty_output_probe(
    tmp_path: Path, complete_comparison: bool, empty_output: bool
) -> None:
    body = (
        "assert generate() == expected"
        if complete_comparison
        else "for name, content in generate().items():\n        assert expected[name] == content"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\nrules:\n  tests/vacuous-assertion: on\n",
            "app/__init__.py": "",
            "app/generator.py": "def generate():\n    return "
            + ("{}" if empty_output else "{'client.py': 'client'}"),
            "tests/test_generator.py": "from app.generator import generate\ndef test_generator():\n    expected = {'client.py': 'client'}\n    "
            + body,
        },
    )
    findings = violations(tmp_path)
    assert [finding.code for finding in findings] == (
        [] if complete_comparison else ["tests/vacuous-assertion"]
    )
    executed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_generator.py",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert executed.returncode == int(complete_comparison and empty_output), (
        executed.stdout + executed.stderr
    )


ECHO_SOURCE = """\
class Client:
    def create_page(self, title): ...


class Pages:
    def __init__(self, client):
        self.client = client

    def create(self, title):
        return self.client.create_page(title=title)


class User:
    def __init__(self, name, email=""):
        self.name = name.strip()
        self.email = email


class Account:
    def __init__(self, balance):
        self.balance = balance

    def withdraw(self, amount):
        self.balance -= amount


def load(): ...


def read():
    return load()
"""


@pytest.mark.parametrize(
    ("body", "kind", "interactions"),
    [
        (
            "client = Mock(spec=Client)\n"
            "client.create_page.return_value = 'page-1'\n"
            "assert Pages(client).create(title='Plan') == 'page-1'",
            "mock_return",
            0,
        ),
        (
            "page = object()\n"
            "client = Mock(spec=Client)\n"
            "client.create_page.return_value = page\n"
            "result = Pages(client).create(title='Plan')\n"
            "assert result is page\n"
            "client.create_page.assert_called_once_with(title='Plan')",
            "mock_return",
            1,
        ),
        (
            "client = Mock(spec=Client)\n"
            "result = Pages(client).create(title='Plan')\n"
            "assert result is client.create_page.return_value\n"
            "assert client.create_page.call_count == 1",
            "mock_return",
            1,
        ),
        (
            "client = Mock(spec=Client, create_page=Mock(return_value=('page', 1)))\n"
            "assert Pages(client).create(title='Plan') == ('page', 1)",
            "mock_return",
            0,
        ),
        (
            "user = User(name='Ada', email='ada@example.com')\n"
            "assert user.name == 'Ada'\n"
            "assert 'ada@example.com' == user.email",
            "constructor_argument",
            0,
        ),
    ],
)
def test_echoed_expectations_are_reported_by_kind(
    tmp_path: Path, body: str, kind: str, interactions: int
) -> None:
    source = (
        "from unittest.mock import Mock\n"
        "from app.pages import Account, Client, Pages, User\n\n\n"
        "def test_echo():\n" + "".join(f"    {line}\n" for line in body.splitlines())
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {tests/echoed-expectation: on}\n",
            "app/__init__.py": "",
            "app/pages.py": ECHO_SOURCE,
            "tests/test_pages.py": source,
        },
    )

    [finding] = violations(tmp_path, CheckOptions(select=("tests/echoed-expectation",)))

    assert (finding.line, finding.message) == (
        5,
        "test_echo only checks values it configured itself",
    )
    assert finding.expected is not None
    assert finding.expected["kind"] == kind
    assert finding.expected["interaction_assertions"] == interactions


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            "client = Mock(spec=Client)\n"
            "client.create_page.return_value = 'page-1'\n"
            "assert Pages(client).create(title='Plan') == 'page-1'\n"
            "assert len(Pages(client).create(title='Plan')) == 6",
            id="transformed-result",
        ),
        pytest.param(
            "user = User(name=' Ada ')\nassert user.name == 'Ada'",
            id="normalized-value",
        ),
        pytest.param(
            "user = Mock(name='Ada')\nassert user.name == 'Ada'", id="mock-name"
        ),
        pytest.param(
            "account = Account(balance=100)\naccount.withdraw(0)\nassert account.balance == 100",
            id="unchanged-balance",
        ),
        pytest.param(
            "client = Mock(spec=Client)\n"
            "client.create_page.return_value = None\n"
            "assert Pages(client).create(title='Plan') is None",
            id="none-result",
        ),
        pytest.param(
            "client = Mock(spec=Client)\n"
            "client.create_page.return_value = 'page-1'\n"
            "with pytest.raises(TypeError):\n"
            "    Pages(client).create()\n"
            "assert Pages(client).create(title='Plan') == 'page-1'",
            id="exception-context",
        ),
        pytest.param(
            "client = Mock(spec=Client)\n"
            "Pages(client).create(title='Plan')\n"
            "client.create_page.assert_called_once_with(title='Plan')",
            id="interaction-check",
        ),
        pytest.param(
            "client = Mock(spec=Client)\n"
            "client.create_page.return_value = 'first'\n"
            "first = Pages(client).create(title='Plan')\n"
            "client.create_page.return_value = 'second'\n"
            "assert first == 'first'",
            id="changed-return-value",
        ),
        pytest.param(
            "clock = Mock()\n"
            "clock.now.return_value = 1.5\n"
            "assert Pages(clock).client.now() == 1.5",
            id="clock-value",
        ),
        pytest.param(
            "class Fake:\n"
            "    def __init__(self, name):\n"
            "        self.name = name\n"
            "fake = Fake(name='Ada')\n"
            "assert fake.name == 'Ada'",
            id="local-fake",
        ),
    ],
)
def test_independent_or_transformed_outcomes_are_not_echoes(
    tmp_path: Path, body: str
) -> None:
    source = (
        "from unittest.mock import Mock\n\nimport pytest\n\n"
        "from app.pages import Account, Client, Pages, User\n\n\n"
        "def test_echo():\n" + "".join(f"    {line}\n" for line in body.splitlines())
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {tests/echoed-expectation: on}\n",
            "app/__init__.py": "",
            "app/pages.py": ECHO_SOURCE,
            "tests/test_pages.py": source,
        },
    )

    assert (
        violations(tmp_path, CheckOptions(select=("tests/echoed-expectation",))) == []
    )


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "from unittest.mock import patch\n\nfrom app.pages import read\n\n\n"
            "@patch('app.pages.load', return_value='settings')\n"
            "def test_read(load):\n"
            "    assert read() == 'settings'\n",
            id="patch-decorator",
        ),
        pytest.param(
            "import unittest\n\nfrom app.pages import User\n\n\n"
            "class UserTest(unittest.TestCase):\n"
            "    def test_name(self):\n"
            "        user = User(name='Ada')\n"
            "        self.assertEqual(user.name, 'Ada')\n",
            id="unittest-assertion",
        ),
    ],
)
def test_patch_decorators_and_unittest_assertions_can_echo(
    tmp_path: Path, source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {tests/echoed-expectation: on}\n",
            "app/__init__.py": "",
            "app/pages.py": ECHO_SOURCE,
            "tests/test_pages.py": source,
        },
    )

    [finding] = violations(tmp_path, CheckOptions(select=("tests/echoed-expectation",)))

    assert finding.expected is not None
    assert [echo["value"] for echo in finding.expected["echoes"]] == [
        "'settings'" if "patch" in source else "'Ada'"
    ]


def test_positive_validation_tests_keep_their_constructor_echo(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {tests/echoed-expectation: on}\n",
            "app/__init__.py": "",
            "app/pages.py": ECHO_SOURCE,
            "tests/test_pages.py": "from app.pages import User\n\n\n"
            "def test_accepts_a_unicode_name():\n"
            "    user = User(name='Zoë')\n"
            "    assert user.name == 'Zoë'\n"
            "\n\n"
            "def test_keeps_the_name():\n"
            "    user = User(name='Zoë')\n"
            "    assert user.name == 'Zoë'\n",
        },
    )

    found = violations(tmp_path, CheckOptions(select=("tests/echoed-expectation",)))

    assert [finding.expected["test"] for finding in found if finding.expected] == [
        "test_keeps_the_name"
    ]


@pytest.mark.parametrize(
    ("manager", "context", "flagged"),
    [
        pytest.param(
            "class Hub:\n    async def __aexit__(self, *exc): return None",
            "async with Hub()",
            False,
            id="async-exit-none",
        ),
        pytest.param(
            "class Hub:\n    def __exit__(self, *exc): pass",
            "with Hub()",
            False,
            id="implicit-none",
        ),
        pytest.param(
            "class Hub:\n    async def __aexit__(self, *exc) -> None: return True",
            "async with Hub()",
            True,
            id="misleading-annotation",
        ),
        pytest.param(
            "class Hub:\n    def __exit__(self, *exc):\n        if exc: return swallow()",
            "with Hub()",
            True,
            id="conditional-exit",
        ),
        pytest.param(
            "@contextmanager\ndef scope():\n    yield",
            "with scope()",
            False,
            id="sync-generator",
        ),
        pytest.param(
            "@asynccontextmanager\nasync def scope():\n    try: yield\n    finally: await close()",
            "async with scope()",
            False,
            id="async-finally",
        ),
        pytest.param(
            "@contextmanager\ndef scope():\n    try: yield\n    except AssertionError: pass",
            "with scope()",
            True,
            id="handler",
        ),
        pytest.param(
            "@contextmanager\ndef scope():\n    try: yield\n    finally: return",
            "with scope()",
            True,
            id="finally-return",
        ),
    ],
)
@pytest.mark.parametrize("local", [True, False], ids=["local", "project"])
def test_assertions_in_known_context_managers(
    tmp_path: Path,
    manager: str,
    context: str,
    flagged: bool,
    local: bool,
) -> None:
    definitions = (
        "from contextlib import contextmanager, asynccontextmanager\n" + manager + "\n"
    )
    imported = f"from app import {context.rsplit(maxsplit=1)[-1].removesuffix('()')}\n"
    test = f"""import asyncio
{definitions if local else imported}
def test_check():
    async def scenario():
        {context}:
            assert answer() == 42
    asyncio.run(scenario())
"""
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "" if local else definitions,
            "tests/test_session.py": test,
        },
    )
    found = violations(root, CheckOptions(select=("tests/missing-outcome-check",)))
    assert len(found) == int(flagged)
    assert all("may swallow" in (item.hint or "") for item in found)


@pytest.mark.parametrize(
    "decorator",
    [
        pytest.param("contextmanager", id="alias"),
        pytest.param("\uff43ontextmanager", id="normalized-identifier"),
    ],
)
def test_context_class_and_aliased_decorator_in_separate_modules(
    tmp_path: Path,
    decorator: str,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": (
                "class Hub:\n"
                "    def __enter__(self): return self\n"
                "    def __exit__(self, *exc): return False\n"
            ),
            "app/tasks.py": (
                f"from contextlib import {decorator} as managed\n"
                "@managed\ndef task():\n    yield\n"
            ),
            "tests/test_session.py": (
                "import asyncio\n"
                "from app import Hub\n"
                "from app.tasks import task\n"
                "def test_check():\n"
                "    async def scenario():\n"
                "        with Hub() as hub, task():\n"
                "            assert isinstance(hub, Hub)\n"
                "    asyncio.run(scenario())\n"
            ),
        },
    )
    assert violations(root, CheckOptions(select=("tests/missing-outcome-check",))) == []
