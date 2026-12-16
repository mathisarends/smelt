from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import load_config
from smelt.config.errors import ConfigError
from smelt.engine.guide import build_guide, resolve_guide_target
from smelt.engine.native_core import project_context
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.diagnostics.violation import Violation

CONFIG = "version: 3\nproject: {root_packages: [app], test_roots: [tests]}\n"
FORBID = CONFIG + "style: {docstrings: forbid}\n"
API = CONFIG + "style: {docstrings: api}\n"


def _project(root: Path, files: dict[str, str], *, config: str = FORBID) -> None:
    write_project(root, {"smelt.yml": config, "app/__init__.py": "", **files})


def _found(root: Path) -> list[tuple[str | None, int | None, str, str | None]]:
    return [
        (v.path, v.line, *_kind(v))
        for v in violations(root)
        if v.code == "layout/forbidden-docstring"
    ]


def _kind(violation: Violation) -> tuple[str, str | None]:
    assert violation.expected is not None
    return violation.expected["kind"], violation.expected["definition"]


def test_forbid_reports_docstrings_and_strings_used_as_comments(
    tmp_path: Path,
) -> None:
    _project(
        tmp_path,
        {
            "app/orders.py": (
                '"""Orders."""\n'
                "class Order:\n"
                '    """An order."""\n'
                "    total: int = 0\n"
                '    """The total in cents."""\n\n'
                "    def pay(self):\n"
                '        """Pay it."""\n'
                "        x = 1\n"
                '        "a note"\n'
                "        return x\n\n"
                "if True:\n"
                '    "a block note"\n'
            )
        },
    )

    assert _found(tmp_path) == [
        ("app/orders.py", 3, "docstring", "Order"),
        ("app/orders.py", 5, "attribute", None),
        ("app/orders.py", 8, "docstring", "pay"),
        ("app/orders.py", 10, "string", None),
        ("app/orders.py", 14, "string", None),
    ]


def test_finding_explains_where_the_content_belongs(tmp_path: Path) -> None:
    _project(tmp_path, {"app/orders.py": 'def pay():\n    """Pay."""\n'})

    [finding] = violations(tmp_path)

    assert (finding.code, finding.message) == (
        "layout/forbidden-docstring",
        "style forbids docstrings",
    )
    assert finding.hint is not None
    assert finding.hint.startswith("Say it in the name, the types and a test")
    assert "style.docstring_readers" in finding.hint


def test_test_modules_are_checked_too(tmp_path: Path) -> None:
    _project(
        tmp_path,
        {
            "app/orders.py": "x = 1\n",
            "tests/test_orders.py": 'def test_pay():\n    """Paying works."""\n',
        },
        config=API,
    )

    assert _found(tmp_path) == [("tests/test_orders.py", 2, "docstring", "test_pay")]


API_SOURCES = {
    "app/__init__.py": "from .orders import LIMIT, Order\n",
    "app/orders.py": (
        "LIMIT = 5\n"
        '"""The most open orders per customer."""\n'
        "RETRIES = 3\n"
        '"""How often to retry."""\n\n'
        "class Order:\n"
        '    """An order."""\n'
        "    total: int = 0\n"
        '    """The total in cents."""\n\n'
        "    def pay(self):\n"
        '        """Pay it."""\n\n'
        "    def _audit(self):\n"
        '        """Audit it."""\n\n'
        "class Ledger:\n"
        '    """Internal."""\n'
    ),
}


def test_api_keeps_docstrings_on_exported_definitions(tmp_path: Path) -> None:
    write_project(tmp_path, {"smelt.yml": API, **API_SOURCES})

    assert _found(tmp_path) == [
        ("app/orders.py", 4, "attribute", None),
        ("app/orders.py", 15, "docstring", "_audit"),
        ("app/orders.py", 18, "docstring", "Ledger"),
    ]
    assert {v.message for v in violations(tmp_path)} == {
        "style keeps attribute docstrings only on the exported API",
        "style keeps docstrings only on the exported API",
    }


@pytest.mark.parametrize(
    ("initializer", "reported"),
    [
        ("from .orders import Order\n__all__ = ['Order']\n", []),
        ("from .api import Order\n", []),
        (
            "from . import orders\nOrder = orders.Order\n__all__ = ['Order']\n",
            [("app/orders.py", 2, "docstring", "Order")],
        ),
    ],
)
def test_api_follows_exports_through_imports_but_not_assignments(
    tmp_path: Path, initializer: str, reported: list[tuple[str, int, str, str]]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": API,
            "app/__init__.py": initializer,
            "app/api.py": "from .orders import Order\n",
            "app/orders.py": 'class Order:\n    """An order."""\n',
        },
    )

    assert _found(tmp_path) == reported


def test_names_left_out_of_all_are_not_exported(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": API,
            "app/__init__.py": "from .orders import Order, Ledger\n__all__ = ['Order']\n",
            "app/orders.py": (
                'class Order:\n    """An order."""\n\n'
                'class Ledger:\n    """Internal."""\n'
            ),
        },
    )

    assert _found(tmp_path) == [("app/orders.py", 5, "docstring", "Ledger")]


READERS = FORBID.replace(
    "style: {docstrings: forbid}",
    "style: {docstrings: forbid, docstring_readers: [harnessed.tool, pydantic.BaseModel]}",
)


def test_docstrings_that_code_reads_at_runtime_stay(tmp_path: Path) -> None:
    _project(
        tmp_path,
        {
            "app/base.py": (
                "from pydantic import BaseModel\n\n"
                "class Input(BaseModel):\n"
                '    """Tool input."""\n'
                "    query: str\n"
                '    """What to search for."""\n'
            ),
            "app/tools.py": (
                "import harnessed\n"
                "from harnessed import tool\n"
                "from app.base import Input\n\n"
                "@tool\n"
                "def search(query: str) -> str:\n"
                '    """Search the web."""\n\n'
                "@harnessed.tool(name='fetch')\n"
                "def fetch(url: str) -> str:\n"
                '    """Fetch a page."""\n\n'
                "class SearchInput(Input):\n"
                '    """Search input."""\n\n'
                "def helper():\n"
                '    """Not read."""\n'
            ),
        },
        config=READERS,
    )

    assert _found(tmp_path) == [("app/tools.py", 17, "docstring", "helper")]


def test_the_rule_needs_the_policy_and_allow_exempts_a_package(
    tmp_path: Path,
) -> None:
    source = 'def pay():\n    """Pay."""\n'
    _project(
        tmp_path,
        {
            "app/orders.py": source,
            "app/legacy/__init__.py": "",
            "app/legacy/billing.py": source,
        },
        config=CONFIG,
    )
    assert _found(tmp_path) == []

    write_project(
        tmp_path,
        {
            "smelt.yml": FORBID
            + "overrides:\n  legacy:\n    match: app.legacy\n    style: {docstrings: allow}\n"
        },
    )

    assert _found(tmp_path) == [("app/orders.py", 2, "docstring", "pay")]


def test_a_scoped_ignore_entry_hides_the_finding(tmp_path: Path) -> None:
    config = (
        FORBID
        + "ignore:\n  - rule: layout/forbidden-docstring\n    paths: [app/cli.py]\n"
        + "    reason: argparse reads the docstring as the command description.\n"
    )
    _project(tmp_path, {"app/cli.py": 'def main():\n    """Run."""\n'}, config=config)

    assert check(tmp_path).report.violations == []


@pytest.mark.parametrize(
    ("mode", "instruction"),
    [
        (
            "forbid",
            "Write no class or function docstrings; say it in names, types and tests",
        ),
        (
            "api",
            "Write docstrings only on exported classes and functions and their public"
            " methods; say the rest in names, types and tests",
        ),
    ],
)
def test_the_guide_follows_the_mode(
    tmp_path: Path, mode: str, instruction: str
) -> None:
    _project(
        tmp_path,
        {"app/orders.py": "x = 1\n"},
        config=CONFIG + f"style: {{docstrings: {mode}}}\n",
    )
    loaded = load_config(tmp_path / "smelt.yml")
    ctx = project_context(loaded)

    guide = build_guide(ctx, resolve_guide_target(ctx, "app/orders.py"), loaded)

    instructions = {entry.code: entry.instruction for entry in guide.entries}
    assert instructions["layout/forbidden-docstring"] == instruction


def test_docstring_readers_must_be_qualified_names(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": CONFIG + "style: {docstring_readers: [tool]}\n"},
    )

    with pytest.raises(
        ConfigError, match="docstring_readers entries must be qualified names"
    ):
        load_config(tmp_path / "smelt.yml")
