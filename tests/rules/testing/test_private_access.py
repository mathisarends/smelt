from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("source", "flagged"),
    [
        ("from app.service import _helper", True),
        ("import app._internal", True),
        ("from app import service as s\ndef test_run(): s._helper()", True),
        ("from app.service import public", False),
        ("from unittest.mock import _ANY", False),
        ("def _helper(): pass\ndef test_run(): _helper()", False),
        ("from app import service as s\ndef test_run(s): s._helper()", False),
        (
            "from app import service as s\ndef test_run():\n    s = fake\n    s._helper()",
            False,
        ),
    ],
)
def test_private_production_access(
    tmp_path: Path, source: str, *, flagged: bool
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/private-access: error\n",
            "app/__init__.py": "",
            "app/service.py": "def _helper(): pass\ndef public(): pass",
            "app/_internal.py": "",
            "tests/test_service.py": source,
        },
    )
    found = violations(tmp_path, CheckOptions(select=("tests/private-access",)))
    assert bool(found) is flagged
    if found:
        assert found[0].expected is not None
        assert found[0].expected["private_target"].startswith("app.")


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "from app.service import (\n    _first as first,  # smelt: ignore[tests/private-access] -- Deliberate parser boundary test.\n    _second as second,\n)\n",
            id="parenthesized-from-import",
        ),
        pytest.param(
            "import app._first as first, \\\n    app._second as second  # smelt: ignore[tests/private-access] -- Deliberate parser boundary test.\n",
            id="continued-import",
        ),
    ],
)
def test_multiline_import_exceptions_cover_only_the_named_alias(
    tmp_path: Path, source: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/private-access: error}\n",
            "app/__init__.py": "",
            "app/service.py": "def _first(): pass\ndef _second(): pass\n",
            "app/_first.py": "",
            "app/_second.py": "",
            "tests/test_service.py": source,
        },
    )
    found = violations(tmp_path)
    assert len(found) == 1
    assert found[0].code == "tests/private-access"
    assert found[0].line == (3 if source.startswith("from") else 1)
    assert found[0].target_module == (
        "app.service._second" if source.startswith("from") else "app._first"
    )


@pytest.mark.parametrize(
    ("source", "provenance"),
    [
        (
            "from app.tabs import Tabs\ndef test_run():\n    tabs = Tabs()\n    tabs._require_control()",
            "constructor",
        ),
        (
            "from app.tabs import Tabs as Controller\ndef test_run(tabs: Controller): tabs._require_control()",
            "annotation",
        ),
        (
            "from app.tabs import Tabs\ndef test_run():\n    tabs: Tabs = build()\n    tabs._require_control()",
            "annotation",
        ),
        (
            "from app.tabs import Tabs\ndef test_run():\n    tabs = Tabs()\n    alias = tabs\n    alias._require_control()",
            "constructor",
        ),
        (
            "import pytest\nfrom app.tabs import Tabs\n@pytest.fixture\ndef tabs() -> Tabs: return Tabs()\ndef test_run(tabs): tabs._require_control()",
            "fixture-return",
        ),
    ],
)
def test_private_instance_reads_have_explicit_provenance(
    tmp_path: Path, source: str, provenance: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/private-access: error\n",
            "app/__init__.py": "",
            "app/tabs.py": "class Tabs:\n    def _require_control(self): pass",
            "tests/test_tabs.py": source,
        },
    )
    [finding] = violations(tmp_path, CheckOptions(select=("tests/private-access",)))
    assert finding.expected is not None
    assert finding.expected["private_target"] == "app.tabs.Tabs._require_control"
    assert finding.expected["provenance"] == provenance
    assert finding.expected["access"] == "instance"


@pytest.mark.parametrize(
    "body",
    [
        "tabs = unknown()\n    tabs._require_control()",
        "tabs = Tabs()\n    tabs = unknown()\n    tabs._require_control()",
        "tabs = Tabs()\n    tabs._secret = 'immutable-probe'",
        "class Fake:\n        def _require_control(self): pass\n    tabs = Fake()\n    tabs._require_control()",
    ],
)
def test_unknown_receivers_local_fakes_and_instance_writes_are_excluded(
    tmp_path: Path, body: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/private-access: error\n",
            "app/__init__.py": "",
            "app/tabs.py": "class Tabs: pass",
            "tests/test_tabs.py": "from app.tabs import Tabs\ndef test_run():\n    "
            + body,
        },
    )
    assert violations(tmp_path, CheckOptions(select=("tests/private-access",))) == []


def test_annotated_conftest_fixture_scope_and_override(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/private-access: error\n",
            "app/__init__.py": "",
            "app/tabs.py": "class Tabs: pass",
            "tests/conftest.py": "import pytest\nfrom app.tabs import Tabs\nfrom collections.abc import Iterator\n@pytest.fixture\ndef tabs() -> Iterator[Tabs]:\n    yield Tabs()",
            "tests/test_tabs.py": "def test_run(tabs): tabs._require_control()",
            "tests/local/conftest.py": "import pytest\n@pytest.fixture\ndef tabs(): return Fake()",
            "tests/local/test_tabs.py": "def test_run(tabs): tabs._require_control()",
            "tests/neighbor/test_tabs.py": "def test_run(tabs): tabs._require_control()",
        },
    )
    found = violations(tmp_path, CheckOptions(select=("tests/private-access",)))
    assert {finding.path for finding in found} == {
        "tests/test_tabs.py",
        "tests/neighbor/test_tabs.py",
    }


@pytest.mark.parametrize(
    "fixture",
    [
        "@pytest.fixture\ndef resource():\n    tabs = Tabs()\n    try:\n        yield tabs, []\n    finally:\n        tabs.close()",
        "@pytest.fixture\ndef resource():\n    return Tabs(), []",
        "@pytest.fixture\ndef resource() -> tuple[Tabs, list]:\n    return build()",
    ],
)
def test_returned_fixture_tuple_preserves_known_production_receiver(
    tmp_path: Path, fixture: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/private-access: error\n",
            "app/__init__.py": "from .tabs import Tabs as Tabs",
            "app/tabs.py": "class Tabs: pass",
            "tests/test_tabs.py": "import pytest\nfrom app import Tabs\n"
            + fixture
            + "\ndef test_run(resource):\n    tabs, _ = resource\n    tabs._require_control()",
        },
    )
    [finding] = violations(tmp_path, CheckOptions(select=("tests/private-access",)))
    assert finding.expected is not None
    assert finding.expected["provenance"] in {"fixture-return", "fixture-inferred"}
    assert finding.expected["private_target"].endswith("Tabs._require_control")


def test_private_class_import_does_not_repeat_for_every_public_instance_operation(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/private-access: error\n",
            "app/__init__.py": "",
            "app/service.py": "class _Service: pass",
            "tests/test_service.py": "from app.service import _Service\ndef test_run():\n    service = _Service()\n    service.run()\n    assert service.status == 'ready'\n    service.__str__()\n    service._inspect()",
        },
    )
    found = violations(tmp_path, CheckOptions(select=("tests/private-access",)))
    assert [(finding.line, finding.target_module) for finding in found] == [
        (1, "app.service._Service"),
        (7, "app.service._Service._inspect"),
    ]


def test_a_workspace_test_keeps_its_own_private_names_but_not_its_packages(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "root"\nversion = "0"\n[tool.uv.workspace]\nmembers = ["foo"]\n',
            "smelt.yml": "version: 3\nproject: {workspace: uv, source_roots: ['.'], test_roots: [tests]}\nrules: {tests/private-access: error}\n",
            "foo/pyproject.toml": '[project]\nname = "foo"\nversion = "0"\n',
            "foo/foo/__init__.py": "",
            "foo/foo/m.py": "def _helper():\n    return 1\n",
            "foo/tests/__init__.py": "",
            "foo/tests/area/__init__.py": "",
            "foo/tests/area/test_n.py": """\
                from foo.m import _helper


                class _Fake:
                    pass


                def test_c() -> None:
                    assert isinstance(_Fake(), _Fake)
                    _Fake._registry = {}
                    assert _Fake._registry == {}
                    assert _helper() == 1
                """,
        },
    )

    found = violations(tmp_path, CheckOptions(select=("tests/private-access",)))

    assert [
        (finding.path, finding.line, finding.target_module) for finding in found
    ] == [("foo/tests/area/test_n.py", 1, "foo.m._helper")]


BROWSER_SOURCE = """\
class Tabs:
    def __init__(self) -> None:
        self._attached: dict[str, object] = {}

    def _attach(self, target: str) -> object:
        return self._attached.setdefault(target, object())


class Browser:
    def __init__(self) -> None:
        self.tabs = Tabs()
        self._closed = False

    def close(self) -> None:
        self._closed = True
"""


def test_instances_from_helpers_new_public_attributes_and_patch_names(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/private-access: error}\n",
            "app/__init__.py": "",
            "app/browser.py": BROWSER_SOURCE,
            "tests/test_browser.py": """\
                import pytest

                from app.browser import Browser


                def _browser() -> tuple[Browser, int]:
                    return Browser(), 1


                def _plain():
                    return Browser()


                def test_tuple_helper() -> None:
                    b, _ = _browser()
                    b.close()
                    assert b._closed


                def test_plain_helper() -> None:
                    b = _plain()
                    assert b._closed


                def test_new() -> None:
                    b = Browser.__new__(Browser)
                    b._closed = True
                    assert b._closed


                def test_object_new() -> None:
                    b = object.__new__(Browser)
                    assert b._closed


                def test_public_chain() -> None:
                    b = Browser()
                    assert b.tabs._attach("page") is b.tabs._attach("page")


                def test_setattr_string(monkeypatch) -> None:
                    b = Browser()
                    monkeypatch.setattr(b, "_closed", True)
                    monkeypatch.delattr(Browser, "_closed")
                """,
        },
    )

    found = violations(tmp_path, CheckOptions(select=("tests/private-access",)))

    assert [
        (
            finding.line,
            finding.target_module,
            finding.expected and finding.expected["access"],
            finding.expected and finding.expected["provenance"],
        )
        for finding in found
    ] == [
        (17, "app.browser.Browser._closed", "instance", "helper-return"),
        (22, "app.browser.Browser._closed", "instance", "helper-inferred"),
        (28, "app.browser.Browser._closed", "instance", "new"),
        (33, "app.browser.Browser._closed", "instance", "new"),
        (38, "app.browser.Tabs._attach", "instance", "attribute"),
        (38, "app.browser.Tabs._attach", "instance", "attribute"),
        (43, "app.browser.Browser._closed", "patch", "constructor"),
        (44, "app.browser.Browser._closed", "patch", "import"),
    ]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            "def _either(flag):\n    if flag:\n        return Browser()\n    return object()\n"
            "def test_run():\n    _either(True)._closed",
            id="ambiguous-return",
        ),
        pytest.param(
            "import functools\n@functools.cache\ndef _cached():\n    return Browser()\n"
            "def test_run():\n    _cached()._closed",
            id="cached-helper",
        ),
        pytest.param(
            "def test_run():\n    Browser().tabs.inner._secret", id="nested-attribute"
        ),
        pytest.param(
            "import app.browser\ndef test_run(monkeypatch):\n    monkeypatch.setattr(app.browser, '_TIMEOUT', 0.01)",
            id="module-patch",
        ),
        pytest.param(
            "def test_run():\n    setattr(Browser(), '_closed', True)", id="setattr"
        ),
        pytest.param(
            "def test_run(monkeypatch, thing):\n    monkeypatch.setattr(thing, '_closed', True)",
            id="unknown-target",
        ),
        pytest.param(
            "def test_run():\n    Browser.__new__(object)._closed", id="explicit-new"
        ),
    ],
)
def test_ambiguous_helpers_deep_chains_and_constant_patches_are_excluded(
    tmp_path: Path, body: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/private-access: error}\n",
            "app/__init__.py": "",
            "app/browser.py": BROWSER_SOURCE + "\n_TIMEOUT = 5.0\n",
            "tests/test_browser.py": "from app.browser import Browser\n" + body + "\n",
        },
    )

    assert violations(tmp_path, CheckOptions(select=("tests/private-access",))) == []
