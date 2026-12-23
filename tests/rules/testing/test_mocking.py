from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.diagnostics.debt import Debt
from smelt.engine.check import CheckOptions
from smelt.engine.snippets import snippet_reader
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


def _project(
    tmp_path: Path, source: str, policy: str, path: str = "tests/domain/test_service.py"
) -> Path:
    section = "tests:\n" if policy.startswith("  ") else ""
    return write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject: {{root_packages: [app]}}\n{section}{policy}",
            "app/__init__.py": "",
            path: source,
        },
    )


@pytest.mark.parametrize(
    "source",
    [
        "from unittest.mock import Mock as Double\ndef test_run(): Double()",
        "from unittest import mock\ndef test_run(): mock.AsyncMock()",
        "import unittest.mock\ndef test_run(): unittest.mock.create_autospec(Service)",
        "def test_run(mocker): mocker.spy(service, 'run')",
        "import pytest\n@pytest.fixture\ndef fixture(mocker): mocker.MagicMock()",
        "from unittest.mock import patch\n@patch('app.repo')\ndef test_run(repo): pass",
    ],
)
def test_domain_mock_policy_covers_construction_and_patching(
    tmp_path: Path, source: str
) -> None:
    root = _project(
        tmp_path, source, "  forbidden_mock_paths: ['tests/**/domain/**']\n"
    )
    [finding] = violations(root, CheckOptions(select=("tests/forbidden-mock",)))
    assert finding.path == "tests/domain/test_service.py"
    assert finding.expected is not None
    assert finding.expected["operation"]


def test_fixture_file_is_covered_but_integration_path_is_allowed(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        "from unittest.mock import Mock\ndef fixture(): return Mock()",
        "  forbidden_mock_paths: ['tests/**/domain/**']\n",
        "tests/domain/conftest.py",
    )
    write_project(
        root,
        {
            "tests/integration/test_http.py": "from unittest.mock import Mock\ndef test_run(): Mock()"
        },
    )
    assert len(violations(root, CheckOptions(select=("tests/forbidden-mock",)))) == 1


@pytest.mark.parametrize(
    ("expression", "flagged"),
    [
        ("patch('app.service')", True),
        ("patch(target='app.service')", True),
        ("patch.multiple('app.service', one=1)", True),
        ("patch.object(module, 'service')", False),
        ("patch.dict(mapping, {})", False),
        ("patch(target)", False),
        ("other.patch('app.service')", False),
    ],
)
def test_string_patch_policy_is_precise(
    tmp_path: Path, expression: str, *, flagged: bool
) -> None:
    root = _project(
        tmp_path,
        f"from unittest.mock import patch\ndef test_run():\n    {expression}\n",
        "rules: {tests/string-patch-target: error}\n",
    )
    assert (
        bool(violations(root, CheckOptions(select=("tests/string-patch-target",))))
        is flagged
    )


def test_patch_count_includes_decorators_and_object_patching(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from unittest.mock import patch\n@patch('app.first')\ndef test_run(mock):\n    patch.object(module, 'second')\n",
        "rules: {tests/excess-patches: {severity: error, max: 1}}\n",
    )
    [finding] = violations(root, CheckOptions(select=("tests/excess-patches",)))
    assert finding.expected is not None
    assert len(finding.expected["patches"]) == 2


@pytest.mark.parametrize(
    ("construction", "use", "reported"),
    [
        ("Double()", "alias.fetch.return_value = 10", True),
        ("Double(spec=None)", "alias.fetch.assert_awaited_once()", True),
        ("Double(spec=Port)", "alias.fetch()", False),
        ("Double(spec_set=Port)", "alias.fetch()", False),
        ("Double(wraps=port)", "alias.fetch()", False),
        ("Double(Port)", "alias.fetch()", False),
        ("Double(**options)", "alias.fetch()", False),
        ("create_autospec(Port)", "alias.fetch()", False),
        ("Double()", "alias(); alias.assert_awaited_once()", False),
        ("Double()", "alias.return_value = 10", False),
        ("Double()", "alias = callback; alias.fetch()", False),
    ],
)
def test_missing_mock_spec_requires_object_use(
    tmp_path: Path, construction: str, *, use: str, reported: bool
) -> None:
    root = _project(
        tmp_path,
        "from unittest.mock import AsyncMock as Double, create_autospec\n"
        f"def test_run():\n    mock = {construction}\n    alias = mock\n    {use}\n",
        "rules: {tests/missing-mock-spec: hint}\n",
    )
    found = violations(root, CheckOptions(select=("tests/missing-mock-spec",)))
    assert [finding.line for finding in found] == ([3] if reported else [])


def test_mock_ban_takes_precedence_over_missing_spec(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from unittest.mock import Mock\ndef test_run():\n    mock = Mock()\n    mock.fetch()\n",
        "  forbidden_mock_paths: ['tests/domain/**']\n"
        "rules: {tests/forbidden-mock: error, tests/missing-mock-spec: hint}\n",
    )
    assert [finding.code for finding in violations(root)] == ["tests/forbidden-mock"]


@pytest.mark.parametrize(("minimum", "reported"), [(3, True), (4, False)])
def test_duplicate_doubles_count_modules_and_list_each_definition(
    tmp_path: Path, minimum: int, *, reported: bool
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
            f"rules: {{tests/duplicate-test-double: {{severity: hint, min_modules: {minimum}}}}}\n",
            "app/__init__.py": "from app.ports import Port\n",
            "app/ports.py": "from typing import Protocol\nclass Port(Protocol): ...\nclass Concrete(Port): ...\n",
            "tests/test_a.py": "from app import Port as Contract\nclass First(Contract): ...\nclass Second(Contract): ...\n",
            "tests/test_b.py": "from app.ports import Port\nclass Third(Port): ...\n",
            "tests/test_c.py": "import app.ports\nclass Fourth(app.ports.Port): ...\n",
            "tests/conftest.py": "from app import Port\nclass Shared(Port): ...\n",
            "tests/support.py": "from app import Port\nclass Shared(Port): ...\n",
            "tests/test_d.py": "from app import Port\ndef test_local():\n    class Local(Port): ...\n",
        },
    )
    found = violations(root, CheckOptions(select=("tests/duplicate-test-double",)))
    assert [(finding.path, finding.line) for finding in found] == (
        [("tests/test_a.py", 2)] if reported else []
    )
    details = [finding.expected or {} for finding in found]
    assert [item.get("port") for item in details] == (
        ["app.ports.Port"] if reported else []
    )
    assert [{double["class"] for double in item["doubles"]} for item in details] == (
        [{"First", "Second", "Third", "Fourth"}] if reported else []
    )


def test_duplicate_doubles_do_not_span_workspace_members(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]\n',
            "smelt.yml": "version: 3\nproject: {workspace: uv, source_roots: [src]}\n",
            "libs/ports/src/ports/__init__.py": "from abc import ABC\nclass Port(ABC): ...\n",
            "libs/ports/tests/test_a.py": "from ports import Port\nclass First(Port): ...\n",
            "libs/client/src/client/__init__.py": "",
            "libs/client/tests/test_b.py": "from ports import Port\nclass Second(Port): ...\n",
            "libs/client/tests/test_c.py": "from ports import Port\nclass Third(Port): ...\n",
        },
    )
    assert violations(root, CheckOptions(select=("tests/duplicate-test-double",))) == []


def test_patch_limit_zero_and_quality_exclusion(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "def test_run(mocker): mocker.patch('app.repo')",
        "  quality_exclude: ['tests/domain/**']\n"
        "rules: {tests/excess-patches: {severity: error, max: 0}}\n",
    )
    assert violations(root, CheckOptions(select=("tests/excess-patches",))) == []


def test_scope_and_inline_suppression_are_honored(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from unittest.mock import patch\ndef test_run():\n    patch('app.repo')  # smelt: ignore[tests/string-patch-target] -- deliberately test lookup\n",
        "rules: {tests/string-patch-target: error}\n",
    )
    write_project(
        root,
        {
            "tests/test_other.py": "from unittest.mock import patch\ndef test_run(): patch('app.repo')"
        },
    )
    outcome = check(
        root,
        CheckOptions(select=("tests/string-patch-target",), paths=("tests/domain",)),
    )
    assert outcome.report.violations == ()
    assert outcome.report.suppressed == 1


def test_an_extra_patch_cannot_hide_behind_existing_debt(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "def test_run(mocker):\n    mocker.patch('app.one')\n    mocker.patch('app.two')\n",
        "rules: {tests/excess-patches: {severity: error, max: 1}}\n",
    )
    options = CheckOptions(select=("tests/excess-patches",))
    initial = check(root, options)
    debt = Debt.from_violations(
        initial.report.violations, snippet_reader(initial.context)
    )
    source = root / "tests/domain/test_service.py"
    source.write_text(source.read_text() + "    mocker.patch('app.three')\n")
    after = check(root, options)
    new, known, _ = debt.match(after.report.violations, snippet_reader(after.context))
    assert len(new) == 1
    assert len(known) == 1
    assert known[0].expected is not None
    assert len(known[0].expected["patch_edges"]) == 2


def test_duplicate_patch_calls_keep_separate_baseline_tokens(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "def test_run(mocker):\n    mocker.patch('app.one')\n    mocker.patch('app.one')\n",
        "rules: {tests/excess-patches: {severity: error, max: 0}}\n",
    )
    outcome = check(root, CheckOptions(select=("tests/excess-patches",)))
    debt = Debt.from_violations(
        outcome.report.violations, snippet_reader(outcome.context)
    )
    assert len({entry.fingerprint for entry in debt.entries}) == 2


@pytest.mark.parametrize(
    ("expression", "flagged"),
    [
        ("monkeypatch.setattr('app.service', replacement)", True),
        ("monkeypatch.setattr(target='app.service', value=replacement)", True),
        ("monkeypatch.setattr('app.service', value=replacement)", True),
        ("monkeypatch.setattr('app.service', replacement, raising=False)", True),
        ("monkeypatch.delattr('app.service', raising=False)", True),
        ("monkeypatch.setattr(module, 'service', replacement)", False),
        ("monkeypatch.setattr(module, name='service', value=replacement)", False),
        ("monkeypatch.setattr('app', 'service', replacement)", False),
        ("monkeypatch.delattr(module, 'service')", False),
        ("monkeypatch.setattr(target, replacement)", False),
        ("monkeypatch.setenv('APP_ENV', 'test')", False),
        ("monkeypatch.setitem(mapping, 'app.service', replacement)", False),
    ],
)
def test_monkeypatch_dotted_target_overloads(
    tmp_path: Path, expression: str, *, flagged: bool
) -> None:
    root = _project(
        tmp_path,
        f"def test_run(monkeypatch):\n    {expression}\n",
        "rules: {tests/string-patch-target: error}\n",
    )
    found = violations(root, CheckOptions(select=("tests/string-patch-target",)))
    assert bool(found) is flagged
    if found:
        assert found[0].expected is not None
        assert found[0].expected["family"] == "pytest.MonkeyPatch"
        assert found[0].expected["provenance"] == "fixture"


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "def test_run(monkeypatch):\n    replacement = monkeypatch\n    replacement.setattr('app.service', fake)",
            id="fixture-alias",
        ),
        pytest.param(
            "import pytest\ndef test_run(mp: pytest.MonkeyPatch): mp.setattr('app.service', fake)",
            id="annotated-parameter",
        ),
        pytest.param(
            "from pytest import MonkeyPatch as MP\ndef test_run():\n    mp = MP()\n    mp.delattr('app.service')",
            id="constructor-alias",
        ),
        pytest.param(
            "def test_run(monkeypatch):\n    with monkeypatch.context() as mp:\n        mp.setattr('app.service', fake)",
            id="fixture-context",
        ),
        pytest.param(
            "from pytest import MonkeyPatch\ndef test_run():\n    with MonkeyPatch.context() as mp:\n        mp.setattr('app.service', fake)",
            id="class-context",
        ),
    ],
)
def test_monkeypatch_aliases_types_and_context_are_counted(
    tmp_path: Path, source: str
) -> None:
    root = _project(
        tmp_path,
        source,
        "  forbidden_mock_paths: ['tests/domain/**']\n"
        "rules: {tests/string-patch-target: error, tests/excess-patches: {severity: error, max: 0}}\n",
    )
    found = violations(root)
    assert {finding.code for finding in found} == {
        "tests/forbidden-mock",
        "tests/string-patch-target",
        "tests/excess-patches",
    }
    assert all(finding.expected is not None for finding in found)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "def helper(monkeypatch): monkeypatch.setattr('app.service', fake)",
            id="non-test-helper",
        ),
        pytest.param(
            "def test_run(monkeypatch):\n    monkeypatch = unrelated\n    monkeypatch.setattr('app.service', fake)",
            id="rebound-fixture",
        ),
        pytest.param(
            "import pytest\n@pytest.fixture\ndef monkeypatch(): return unrelated\ndef test_run(monkeypatch): monkeypatch.setattr('app.service', fake)",
            id="custom-fixture",
        ),
        pytest.param(
            "def test_run(monkeypatch):\n    monkeypatch.setenv('NAME', 'value')\n    monkeypatch.delenv('NAME')\n    monkeypatch.setitem(mapping, 'key', 'value')\n    monkeypatch.chdir(directory)",
            id="environment-only",
        ),
    ],
)
def test_unrelated_monkeypatch_and_environment_setup_are_not_mocks(
    tmp_path: Path, source: str
) -> None:
    root = _project(
        tmp_path,
        source,
        "  forbidden_mock_paths: ['tests/domain/**']\n"
        "rules: {tests/excess-patches: {severity: error, max: 0}}\n",
    )
    assert violations(root) == []


SUBJECT_SOURCE = """\
class Client:
    def __init__(self, token: str) -> None:
        self.token = token

    async def create_page(self, title: str) -> str:
        return title


class Pages:
    def __init__(self, client: Client) -> None:
        self._client = client
        self._retries = 3

    async def create(self, title: str) -> str:
        return await self._client.create_page(title=title)


class Tab:
    def __init__(self, name: str) -> None:
        self.name = name

    def layout_changed(self) -> None:
        pass

    def handle(self, event: str) -> None:
        self.layout_changed()

    def _now(self) -> float:
        return 0.0
"""


def _subject_project(tmp_path: Path, tests: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/stubbed-subject: warning}\n",
            "app/__init__.py": "",
            "app/tabs.py": SUBJECT_SOURCE,
            "tests/test_tabs.py": tests,
        },
    )


def test_stubbed_subject_reports_methods_and_private_collaborators(
    tmp_path: Path,
) -> None:
    root = _subject_project(
        tmp_path,
        """\
        import pytest
        from unittest.mock import AsyncMock, Mock, patch

        from app.tabs import Client, Pages, Tab


        class FakeClient:
            async def create_page(self, title: str) -> str:
                return title


        @pytest.fixture
        def tab() -> Tab:
            return Tab("t1")


        def test_assigned_method() -> None:
            tab = Tab("t1")
            tab.layout_changed = Mock()
            tab.handle("resize")
            tab.layout_changed.assert_called_once()


        async def test_collaborator_method() -> None:
            pages = Pages(client=Client(token="t"))
            pages._client.create_page = AsyncMock(return_value="page")
            await pages.create(title="Plan")
            pages._client.create_page.assert_awaited_once_with(title="Plan")


        async def test_collaborator_fake() -> None:
            pages = Pages(client=Client(token="t"))
            pages._client = FakeClient()
            assert await pages.create(title="Plan") == "Plan"


        def test_patched_clock(tab: Tab, monkeypatch) -> None:
            monkeypatch.setattr(tab, "_now", lambda: 1.0)
            tab.handle("resize")


        def test_patched_class() -> None:
            with patch.object(Tab, "layout_changed") as changed:
                Tab("t1").handle("resize")
            changed.assert_called_once()
        """,
    )

    found = violations(root, CheckOptions(select=("tests/stubbed-subject",)))

    assert [
        (
            item.line,
            item.expected["test"],
            item.expected["kind"],
            item.expected["via"],
            item.expected["receiver"],
            item.expected["provenance"],
        )
        for item in found
        if item.expected is not None
    ] == [
        (19, "test_assigned_method", "method", "assignment", "tab", "constructor"),
        (
            26,
            "test_collaborator_method",
            "private_collaborator",
            "assignment",
            "pages",
            "constructor",
        ),
        (
            33,
            "test_collaborator_fake",
            "private_collaborator",
            "assignment",
            "pages",
            "constructor",
        ),
        (
            38,
            "test_patched_clock",
            "method",
            "monkeypatch.setattr",
            "tab",
            "fixture-return",
        ),
        (43, "test_patched_class", "method", "patch.object", "class", "import"),
    ]
    assert found[1].target_module == "app.tabs.Pages._client.create_page"
    assert found[1].expected is not None
    assert found[1].expected["seam"] == "app.tabs.Pages._client"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            "    tab = Tab('t1')\n    tab.layout_changed = Mock()\n    tab.layout_changed()\n",
            id="direct-call",
        ),
        pytest.param(
            "    tab = Mock(spec=Tab)\n    tab.layout_changed = Mock()\n    tab.handle('resize')\n",
            id="mock-receiver",
        ),
        pytest.param(
            "    class LocalTab(Tab): ...\n    tab = LocalTab('t1')\n    tab.layout_changed = Mock()\n    tab.handle('resize')\n",
            id="local-subclass",
        ),
        pytest.param(
            "    pages = Pages(Client('t'))\n    monkeypatch.setattr(pages, '_retries', 0)\n    pages.create('Plan')\n",
            id="noncallable-value",
        ),
        pytest.param(
            "    tab = Tab('t1')\n    tab.name = Mock()\n    tab.handle('resize')\n",
            id="unrelated-attribute",
        ),
        pytest.param(
            "    tab = Tab('t1')\n    tab.layout_changed = Mock(wraps=tab.layout_changed)\n    tab.handle('resize')\n",
            id="wraps",
        ),
        pytest.param(
            "    tab = Tab('t1')\n    original = tab.layout_changed\n    def spy():\n        original()\n    tab.layout_changed = spy\n    tab.handle('resize')\n",
            id="manual-spy",
        ),
        pytest.param(
            "    monkeypatch.setattr(Tab, 'layout_changed', lambda self: None)\n    render(Tab('t1'))\n",
            id="class-patch",
        ),
    ],
)
def test_stubbed_subject_excludes_doubles_values_and_spies(
    tmp_path: Path, body: str
) -> None:
    root = _subject_project(
        tmp_path,
        "from unittest.mock import Mock\n\nfrom app.tabs import Client, Pages, Tab\n\n\n"
        f"def test_case(monkeypatch) -> None:\n{body}",
    )

    assert violations(root, CheckOptions(select=("tests/stubbed-subject",))) == []


def test_missing_mock_spec_follows_fixture_mocks_to_their_construction(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/missing-mock-spec: hint}\n",
            "app/__init__.py": "",
            "tests/conftest.py": "import pytest\nfrom unittest.mock import AsyncMock\n\n\n@pytest.fixture\ndef gateway():\n    return AsyncMock()\n",
            "tests/test_sync.py": """\
                import pytest
                from unittest.mock import Mock


                @pytest.fixture
                def clock():
                    clock = Mock()
                    yield clock


                @pytest.fixture
                def passed():
                    return Mock()


                def test_sync(gateway, clock, passed) -> None:
                    gateway.fetch.return_value = []
                    clock.now.return_value = 1.0
                    run(passed)
                """,
        },
    )

    found = violations(root, CheckOptions(select=("tests/missing-mock-spec",)))

    assert [(item.path, item.line) for item in found] == [
        ("tests/conftest.py", 7),
        ("tests/test_sync.py", 7),
    ]


@pytest.mark.parametrize(
    ("body", "flagged"),
    [
        (
            "    Tab(SimpleNamespace(page=SimpleNamespace(bring_to_front=AsyncMock())))\n",
            True,
        ),
        (
            "    cdp = SimpleNamespace(send=lambda message: None)\n    open_tab(cdp)\n",
            True,
        ),
        ("    page = AsyncMock()\n    Tab(SimpleNamespace(page=page))\n", True),
        ("    Tab(SimpleNamespace(page='about:blank', width=800))\n", False),
        ("    make_tab(SimpleNamespace(page=AsyncMock()))\n", False),
        (
            "    cdp = SimpleNamespace(send=AsyncMock())\n    cdp = object()\n    open_tab(cdp)\n",
            False,
        ),
    ],
)
def test_missing_mock_spec_reports_namespace_stand_ins_passed_to_production(
    tmp_path: Path, body: str, *, flagged: bool
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/missing-mock-spec: hint}\n",
            "app/__init__.py": "",
            "app/tabs.py": "class Tab:\n    def __init__(self, cdp: object) -> None:\n        self.cdp = cdp\n\n\ndef open_tab(cdp: object) -> Tab:\n    return Tab(cdp)\n",
            "tests/test_tabs.py": "from types import SimpleNamespace\nfrom unittest.mock import AsyncMock\n\nfrom app.tabs import Tab, open_tab\n\n\n"
            f"def make_tab(cdp: object) -> object:\n    return cdp\n\n\ndef test_case() -> None:\n{body}",
        },
    )

    found = violations(root, CheckOptions(select=("tests/missing-mock-spec",)))

    assert bool(found) is flagged
    if found:
        assert found[0].expected is not None
        assert found[0].expected["constructor"] == "types.SimpleNamespace"
        assert found[0].expected["passed_to"].startswith("app.tabs.")
