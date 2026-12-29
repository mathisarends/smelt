from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import add_packs, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

POLICY = """\
version: 5
project: {root_packages: [app]}
overrides:
  signatures:
    match: app
    rules:
      complexity/excess-positional-parameters: {state: on, max: {limit}}
"""
SELECT = CheckOptions(select=("complexity/excess-positional-parameters",))


def test_protocol_owns_only_matching_implementation_signatures(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": POLICY.replace("{limit}", "2"),
            "app/__init__.py": "",
            "app/contract.py": """\
                from typing import Protocol, Any
                class Storage(Protocol):
                    def close(self) -> None: ...
                    def load(self, bucket: str, key: str, version: str) -> dict[str, Any]: ...
                """,
            "app/storage.py": """\
                from typing import Any
                class Disk:
                    def close(self) -> None: ...
                    def load(self, bucket: str, key: str, version: str) -> dict[str, Any]: ...
                class Partial:
                    def load(self, bucket: str, key: str, version: str) -> dict[str, Any]: ...
                class Wider:
                    def close(self) -> None: ...
                    def load(self, bucket: str, key: str, version: str, region: str) -> dict[str, Any]: ...
                """,
        },
    )
    selected = CheckOptions(
        select=("complexity/excess-positional-parameters", "typing/untyped-dict-return")
    )

    found = violations(root, selected)

    assert [(v.path, v.line) for v in found] == [
        ("app/contract.py", 4),
        ("app/contract.py", 4),
        ("app/storage.py", 6),
        ("app/storage.py", 6),
        ("app/storage.py", 9),
        ("app/storage.py", 9),
    ]


@pytest.mark.parametrize(
    ("contract_import", "client_import", "annotation"),
    [
        ("from one import Item", "from two import Item", "list[Item]"),
        ("from one import Item", "from two import Item", "'list[Item]'"),
        ("from one import *", "from two import *", "Item"),
    ],
    ids=["import", "quoted", "star-import"],
)
def test_identically_spelled_unrelated_types_keep_both_findings(
    tmp_path: Path, contract_import: str, client_import: str, annotation: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": POLICY.replace("{limit}", "2"),
            "app/__init__.py": "",
            "app/contract.py": (
                f"from typing import Protocol\n{contract_import}\n"
                "class Queue(Protocol):\n"
                f"    def send(self, ids: {annotation}, x: int, y: int): ...\n"
            ),
            "app/client.py": (
                f"{client_import}\n"
                "class Client:\n"
                f"    def send(self, ids: {annotation}, x: int, y: int): ...\n"
            ),
        },
    )

    assert {v.path for v in violations(root, SELECT)} == {
        "app/contract.py",
        "app/client.py",
    }


@pytest.mark.parametrize(
    "annotation",
    ["Item", "'list[Item]'", "Literal['open']", "'Literal[\"open\"] | None'"],
)
def test_matching_types_from_one_definition_share_the_finding(
    tmp_path: Path, annotation: str
) -> None:
    method = f"    @property\n    def key(self) -> str: ...\n    def send(self, ids: {annotation}, x: int, y: int): ...\n"
    imports = "from typing import Literal, Protocol\nfrom .items import Item\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": POLICY.replace("{limit}", "2"),
            "app/__init__.py": "",
            "app/items.py": "class Item: ...\n",
            "app/contract.py": f"{imports}class Queue(Protocol):\n{method}",
            "app/client.py": f"{imports}class Client:\n{method}",
        },
    )

    [finding] = violations(root, SELECT)

    assert finding.path == "app/contract.py"


def test_an_implementation_under_another_limit_keeps_its_finding(
    tmp_path: Path,
) -> None:
    method = "    def send(self, a, b, c, d): ...\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 5
                project: {root_packages: [app]}
                rules: {complexity/excess-positional-parameters: {state: on, max: 3}}
                overrides:
                  - match: app.strict
                    rules: {complexity/excess-positional-parameters: {max: 2}}
                """,
            "app/__init__.py": "",
            "app/contract.py": f"from typing import Protocol\nclass Queue(Protocol):\n{method}",
            "app/client.py": f"class Client:\n{method}",
            "app/strict/__init__.py": f"class Strict:\n{method}",
        },
    )

    assert {v.path for v in violations(root, SELECT)} == {
        "app/contract.py",
        "app/strict/__init__.py",
    }


def test_protocol_without_a_finding_does_not_hide_the_implementation(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": POLICY.replace("{limit}", "2").replace(
                "match: app", "match: app.storage"
            ),
            "app/__init__.py": "",
            "app/contract.py": "from typing import Protocol\nclass Storage(Protocol):\n    def load(self, a, b, c): ...\n",
            "app/storage/__init__.py": "class Disk:\n    def load(self, a, b, c): ...\n",
        },
    )

    [finding] = violations(root)

    assert finding.path == "app/storage/__init__.py"


def _project(tmp_path: Path, source: str, *, limit: int = 2) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": POLICY.replace("{limit}", str(limit)),
            "app/__init__.py": "",
            "app/browser.py": source,
        },
    )


def test_reports_parameters_beyond_the_limit(tmp_path: Path) -> None:
    source = "def connect(user, run, tab, retry):\n    return 1\n"
    root = _project(tmp_path, source)
    [finding] = violations(root)
    assert (finding.code, finding.path, finding.line, finding.column) == (
        "complexity/excess-positional-parameters",
        "app/browser.py",
        1,
        1,
    )
    assert finding.message == (
        'connect accepts 4 positional parameters; contract "signatures" allows 2'
    )
    assert finding.expected == {
        "contract": "signatures",
        "max_positional_parameters": 2,
        "function": "connect",
        "positional": ["user", "run", "tab", "retry"],
        "keyword_only_candidates": ["tab", "retry"],
        "automatic_rewrite": False,
        "suggested_rewrite": True,
    }
    assert finding.hint == (
        "Make tab, retry keyword-only by placing * after run; "
        "pass them by keyword at call sites."
    )
    assert (root / "app/browser.py").read_text() == source


@pytest.mark.parametrize(
    "source",
    [
        "def connect(user, run):\n    return 1\n",
        "class Browser:\n    def connect(self, user, run):\n        return 1\n",
        "class Browser:\n    @classmethod\n    def connect(cls, user, run):\n        return 1\n",
        "class Browser:\n    def __exit__(self, kind, error, trace):\n        return None\n",
        "from typing import overload\n\n\n@overload\ndef connect(a, b, c) -> int: ...\n",
        "from typing import override\n\n\nclass Browser:\n    @override\n    def connect(self, a, b, c):\n        return 1\n",
    ],
)
def test_accepts_signatures_within_the_policy(tmp_path: Path, source: str) -> None:
    assert violations(_project(tmp_path, source)) == []


@pytest.mark.parametrize(
    ("source", "name", "positional"),
    [
        (
            "class Browser:\n    @staticmethod\n    def connect(user, run, tab):\n        return 1\n",
            "connect",
            ["user", "run", "tab"],
        ),
        (
            "class Browser:\n    async def connect(self, user, run, tab):\n        return 1\n",
            "connect",
            ["user", "run", "tab"],
        ),
        (
            "def connect(user, run, tab, /):\n    return 1\n",
            "connect",
            ["user", "run", "tab"],
        ),
        (
            "def outer():\n    def inner(a, b, c):\n        return a\n    return inner\n",
            "inner",
            ["a", "b", "c"],
        ),
        (
            "if True:\n    def connect(a, b, c):\n        return a\n",
            "connect",
            ["a", "b", "c"],
        ),
    ],
)
def test_reports_methods_static_nested_and_positional_only(
    tmp_path: Path, source: str, name: str, positional: list[str]
) -> None:
    [finding] = violations(_project(tmp_path, source))
    assert finding.expected is not None
    assert (finding.expected["function"], finding.expected["positional"]) == (
        name,
        positional,
    )


def test_zero_limit_requires_keyword_only_parameters(tmp_path: Path) -> None:
    source = "class Browser:\n    def tabs(self, user_id):\n        return []\n"
    [finding] = violations(_project(tmp_path, source, limit=0))
    assert finding.hint == (
        "Make user_id keyword-only by placing * before the first parameter; "
        "pass them by keyword at call sites."
    )


def test_inactive_without_policy(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/browser.py": "def connect(a, b, c):\n    return 1\n",
        },
    )
    assert violations(root, SELECT) == []


def test_closest_package_policy_wins(tmp_path: Path) -> None:
    config = POLICY.replace("{limit}", "2") + (
        "  legacy:\n    match: app.legacy\n    rules:\n"
        "      complexity/excess-positional-parameters: {max: 4}\n"
    )
    root = write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/legacy/__init__.py": "",
            "app/legacy/client.py": "def connect(a, b, c, d):\n    return 1\n",
            "app/client.py": "def connect(a, b, c):\n    return 1\n",
        },
    )
    assert [finding.path for finding in violations(root)] == ["app/client.py"]


def test_ignores_tests(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": POLICY.replace("{limit}", "0"),
            "app/__init__.py": "",
            "tests/test_browser.py": "def test_tabs(tmp_path, monkeypatch):\n    assert tmp_path\n",
        },
    )
    assert violations(root) == []


def test_structure_limit_applies_to_every_package(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            rules: {complexity/excess-positional-parameters: {state: on, max: 1}}
            """,
            "app/__init__.py": "",
            "app/browser.py": "def connect(user, run):\n    return 1\n",
        },
    )
    [finding] = violations(root)
    assert finding.message == (
        "connect accepts 2 positional parameters; style allows 1"
    )
    assert finding.expected is not None
    assert finding.expected["contract"] == "style"


def test_rule_selection_without_a_limit_uses_the_default(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            rules: {complexity/excess-positional-parameters: on}
            """,
            "app/__init__.py": "",
            "app/browser.py": (
                "def five(a, b, c, d, e):\n    return 1\n\n\n"
                "def six(a, b, c, d, e, f):\n    return 1\n"
            ),
        },
    )
    [finding] = violations(root)
    assert finding.message == "six accepts 6 positional parameters; default allows 5"
    assert finding.expected is not None
    assert finding.expected["contract"] is None


def test_contract_activation_is_limited_to_its_package(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            overrides:
              api: {match: app.api, rules: {complexity/excess-positional-parameters: {state: on, max: 1}}}
            """,
            "app/__init__.py": "",
            "app/core.py": "def wide(a, b, c, d, e, f):\n    return 1\n",
            "app/api/__init__.py": "",
            "app/api/routes.py": "def route(a, b):\n    return 1\n",
        },
    )
    assert [(v.path, v.code) for v in violations(root)] == [
        ("app/api/routes.py", "complexity/excess-positional-parameters")
    ]


@pytest.mark.parametrize(
    "router",
    [
        "fastapi.FastAPI",
        "fastapi.APIRouter",
        "fastapi_canon.Router",
        "fastapi_canon.APIRouter",
    ],
)
def test_only_resolved_http_handlers_are_exempt(tmp_path: Path, router: str) -> None:
    module, _, name = router.rpartition(".")
    source = f"""
from {module} import {name} as Router
api = Router()

@api.put("/days")
async def edit(day, user, service):
    return helper(day, user, service)

def helper(day, user, service): ...

@other.put("/days")
def unknown(day, user, service): ...
"""
    root = _project(tmp_path, source)
    add_packs(root, "fastapi", "fastapi-canon")
    found = violations(root, SELECT)
    assert [item.expected["function"] for item in found if item.expected] == [
        "helper",
        "unknown",
    ]
