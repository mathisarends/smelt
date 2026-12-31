from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
SELECT = CheckOptions(select=("modeling/anonymous-tuple-record",))
HEADER = "from uuid import UUID\n\n\n"


def _project(tmp_path: Path, source: str) -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": CONFIG, "app/__init__.py": "", "app/browser.py": source},
    )


def test_reports_dict_value_tuple_from_the_issue(tmp_path: Path) -> None:
    source = HEADER + (
        "class Registry:\n"
        "    def __init__(self) -> None:\n"
        "        self._connections: dict[UUID, tuple[UUID, UUID, str]] = {}\n"
    )
    root = _project(tmp_path, source)
    [finding] = violations(root, SELECT)
    assert (finding.code, finding.path, finding.line, finding.column) == (
        "modeling/anonymous-tuple-record",
        "app/browser.py",
        6,
        39,
    )
    assert finding.message == (
        "tuple[UUID, UUID, str] leaves its fields unnamed (repeated element type)"
    )
    assert finding.expected == {
        "tuple": "tuple[UUID, UUID, str]",
        "elements": ["UUID", "UUID", "str"],
        "repeated": ["UUID"],
        "min_items": 3,
        "automatic_rewrite": False,
    }
    assert finding.hint == "Name the fields with a NamedTuple or frozen dataclass."
    assert (root / "app/browser.py").read_text() == source


@pytest.mark.parametrize(
    ("source", "spelled"),
    [
        (
            "def _route(pair: tuple[UUID, UUID, str]) -> None: ...\n",
            "tuple[UUID, UUID, str]",
        ),
        ("def route() -> tuple[int, str, bytes]: ...\n", "tuple[int, str, bytes]"),
        (
            "def _route(*pairs: tuple[int, int, int]) -> None: ...\n",
            "tuple[int, int, int]",
        ),
        ("ROUTES: list[tuple[str, str, str]] = []\n", "tuple[str, str, str]"),
        ("type Route = tuple[UUID, UUID, str]\n", "tuple[UUID, UUID, str]"),
        (
            "from typing import TypeAlias\n\nRoute: TypeAlias = tuple[UUID, UUID, str]\n",
            "tuple[UUID, UUID, str]",
        ),
        (
            "from typing import Tuple\n\nROUTE: Tuple[int, int, int] = (1, 2, 3)\n",
            "Tuple[int, int, int]",
        ),
        (
            "def route() -> tuple[tuple[int, int, int], str]: ...\n",
            "tuple[int, int, int]",
        ),
    ],
)
def test_reports_annotation_positions(
    tmp_path: Path, source: str, spelled: str
) -> None:
    [finding] = violations(_project(tmp_path, HEADER + source), SELECT)
    assert finding.expected is not None
    assert finding.expected["tuple"] == spelled


def test_public_inputs_keep_accepting_plain_tuples(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "def crop(size: tuple[int, int, int]) -> tuple[int, int, int]: return size\n"
        "class Image:\n"
        "    def __init__(self, size: tuple[int, int, int]): self.size = size\n"
        "    def resize(self, size: tuple[int, int, int]): ...\n"
        "    def _resize(self, size: tuple[int, int, int]): ...\n"
        "def outer():\n"
        "    def local(size: tuple[int, int, int]): ...\n",
    )

    found = violations(root, SELECT)

    assert [v.line for v in found] == [1, 5, 7]
    assert "parameter" not in found[0].message


def test_names_the_parameter_of_a_private_constructor(tmp_path: Path) -> None:
    source = HEADER + (
        "class _Client:\n"
        "    def __init__(\n"
        "        self, *, reconnect_backoff: tuple[float, float, float] = (1.0, 10.0, 30.0)\n"
        "    ) -> None:\n"
        "        self._backoff = reconnect_backoff\n"
    )
    [finding] = violations(_project(tmp_path, source), SELECT)
    assert (finding.line, finding.column) == (6, 37)
    assert finding.message == (
        "tuple[float, float, float] in parameter reconnect_backoff leaves its fields"
        " unnamed (repeated element type)"
    )
    assert finding.expected == {
        "tuple": "tuple[float, float, float]",
        "parameter": "reconnect_backoff",
        "elements": ["float", "float", "float"],
        "repeated": ["float"],
        "min_items": 3,
        "automatic_rewrite": False,
    }


@pytest.mark.parametrize(
    "source",
    [
        "class Client:\n    def __init__(self, pair: tuple[str, int]) -> None: ...\n",
        "class Client:\n    def __init__(self, keys: tuple[str, ...]) -> None: ...\n",
        "from typing import overload\n\n\nclass Client:\n    @overload\n"
        "    def __init__(self, pair: tuple[int, int, int]) -> None: ...\n",
        "class Client:\n    def __new__(cls, pair: tuple[int, int, int]) -> 'Client': ...\n",
    ],
)
def test_accepts_constructor_shapes_the_rule_does_not_name(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, HEADER + source), SELECT) == []


@pytest.mark.parametrize(
    "source",
    [
        "def route(pair: tuple[UUID, str]) -> None: ...\n",
        "def route(ids: tuple[UUID, ...]) -> None: ...\n",
        "def route() -> tuple[()]: ...\n",
        "def route(pair: 'tuple[UUID, UUID]') -> None: ...\n",
        "ROUTE = (1, 2, 3)\n",
        "class Grid:\n    def __getitem__(self, key: tuple[int, int]) -> int: ...\n",
        "from typing import override\n\n\nclass Grid:\n    @override\n    def get(self, key: tuple[int, int]) -> int: ...\n",
    ],
)
def test_accepts_named_variadic_and_dictated_shapes(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, HEADER + source), SELECT) == []


def test_ignores_tests(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "tests/test_browser.py": "PAIR: tuple[int, int] = (1, 2)\n",
        },
    )
    assert violations(root, SELECT) == []


@pytest.mark.parametrize("pair", ["int, int", "UUID, UUID", "str, int"])
def test_pairs_do_not_imply_a_record(tmp_path: Path, pair: str) -> None:
    root = _project(tmp_path, HEADER + f"def dimensions() -> tuple[{pair}]: ...\n")
    assert violations(root, SELECT) == []


def test_min_items_is_inclusive_and_can_be_refined_for_a_package(
    tmp_path: Path,
) -> None:
    source = "def pair() -> tuple[int, int]: ...\ndef triple() -> tuple[int, str, float]: ...\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + "rules: {modeling/anonymous-tuple-record: {min_items: 4}}\n"
            "overrides:\n  - match: app.geometry\n    rules:\n      modeling/anonymous-tuple-record: {min_items: 2}\n",
            "app/__init__.py": "",
            "app/storage.py": source,
            "app/geometry/__init__.py": source,
        },
    )
    found = violations(root)
    assert [(v.path, v.line) for v in found] == [
        ("app/geometry/__init__.py", 1),
        ("app/geometry/__init__.py", 2),
    ]
