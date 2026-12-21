from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import add_rules, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "pydantic/type-adapter-naming-convention"
OPTIONS = CheckOptions(select=(RULE,))
IMPORT = "from pydantic import TypeAdapter\n"


def _project(tmp_path: Path, source: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": "version: 4\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/broker.py": source,
        },
    )


def test_module_adapters_are_distinct_from_their_results(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        from pydantic import TypeAdapter
        _HOLDINGS = TypeAdapter(tuple[Holding, ...])
        _JSON = TypeAdapter(JsonValue)
        _CALENDAR_ADAPTER = TypeAdapter(list[CalendarDay])
        holdings = _HOLDINGS.validate_python(payload)
        """,
    )

    holdings, payload = violations(root, OPTIONS)

    assert (holdings.code, holdings.path, holdings.line, holdings.column) == (
        RULE,
        "app/broker.py",
        2,
        1,
    )
    assert holdings.expected == {
        "name": "_HOLDINGS",
        "suggested_name": "_HOLDINGS_ADAPTER",
        "automatic_rename": False,
    }
    assert holdings.hint is not None
    assert "Rename _HOLDINGS to _HOLDINGS_ADAPTER" in holdings.hint
    assert holdings.fix is None
    assert payload.line == 3
    assert payload.expected is not None
    assert payload.expected["suggested_name"] == "_JSON_ADAPTER"


@pytest.mark.parametrize(
    "source",
    [
        "import pydantic as p\norders: p.TypeAdapter[int] = p.TypeAdapter(int)",
        "from pydantic import TypeAdapter as TA\norders = TA[int](int)",
        "from pydantic.type_adapter import TypeAdapter\norders = TypeAdapter(int)",
    ],
)
def test_imports_and_annotations_preserve_lowercase_names(
    tmp_path: Path, source: str
) -> None:
    [finding] = violations(_project(tmp_path, source), OPTIONS)

    assert finding.expected is not None
    assert finding.expected["suggested_name"] == "orders_adapter"


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(IMPORT + "data_adapter = TypeAdapter(int)", id="suffix"),
        pytest.param(IMPORT + "_ADAPTER = TypeAdapter(int)", id="role-only"),
        pytest.param(IMPORT + "adapter = TypeAdapter(int)", id="lowercase-role"),
        pytest.param(IMPORT + "data = TypeAdapter(int).validate_python(x)", id="data"),
        pytest.param(IMPORT + "class C:\n    data = TypeAdapter(int)", id="class"),
        pytest.param(IMPORT + "def f():\n    data = TypeAdapter(int)", id="local"),
        pytest.param(IMPORT + "obj.data = TypeAdapter(int)", id="attribute"),
        pytest.param(IMPORT + "a = b = TypeAdapter(int)", id="chain"),
        pytest.param(
            "from other import TypeAdapter\ndata = TypeAdapter(int)", id="other"
        ),
        pytest.param(
            IMPORT + "TypeAdapter = other\ndata = TypeAdapter(int)", id="shadow"
        ),
        pytest.param(
            IMPORT + "from other import *\ndata = TypeAdapter(int)", id="star"
        ),
        pytest.param(IMPORT + "data = TypeAdapter(int)\ndata = other", id="rebound"),
    ],
)
def test_other_bindings_stay_quiet(tmp_path: Path, source: str) -> None:
    assert violations(_project(tmp_path, source), OPTIONS) == []


def test_a_taken_name_is_never_suggested(tmp_path: Path) -> None:
    root = _project(tmp_path, IMPORT + "ITEM = TypeAdapter(int)\nITEM_ADAPTER = other")

    [finding] = violations(root, OPTIONS)

    assert finding.expected is not None
    assert finding.expected["suggested_name"] is None
    assert finding.hint is not None
    assert "ITEM_ADAPTER" not in finding.hint


def test_only_configured_production_modules_are_checked(tmp_path: Path) -> None:
    source = IMPORT + "FRAME = TypeAdapter(Frame)"
    root = _project(tmp_path, source)
    write_project(root, {"tests/test_broker.py": source})
    assert violations(root) == []

    add_rules(root, {RULE: "error"})

    assert [(v.path, v.severity.value) for v in violations(root)] == [
        ("app/broker.py", "error")
    ]
