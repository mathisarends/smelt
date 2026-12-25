from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

_RULE = "typing/redundant-optional-collection"
_SELECTED = CheckOptions(select=(_RULE,))
_IMPORTS = (
    "import collections.abc as cabc\n"
    "from collections.abc import Iterable, Mapping, Sequence\n"
    "from typing import Annotated, Optional, Union\n"
)
_LINE = _IMPORTS.count("\n") + 1


def _project(root: Path, source: str) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "app/report.py": _IMPORTS + textwrap.dedent(source),
        },
    )


def _function(root: Path, body: str, *, annotation: str = "list[str] | None") -> Path:
    lines = textwrap.indent(textwrap.dedent(body), "    ")
    return _project(root, f"def render(columns: {annotation} = None):\n{lines}\n")


@pytest.mark.parametrize(
    "body",
    [
        "return columns or []",
        "return sorted(columns or ())",
        "return columns if columns is not None else []",
        "return [] if columns is None else columns",
        "return list(columns) if columns is not None else []",
        "return () if columns is None else tuple(columns)",
        "return columns if columns else list()",
        "for column in columns or []:\n    show(column)",
        "names = columns or []\nshow(names)\nreturn names",
        "show(columns or [])\nreturn lambda: columns or []",
        "columns = columns or []\nshow(columns)\nreturn len(columns)",
        "columns = list(columns or [])\ncolumns.append(1)\nreturn columns",
        "if columns is None:\n    columns = []\nreturn len(columns)",
        "if not columns:\n    columns = []\nreturn len(columns)",
        "header()\ncolumns: list[str] = [] if columns is None else columns\nshow(columns)",
    ],
)
def test_a_parameter_that_only_replaces_none_is_reported(
    tmp_path: Path, body: str
) -> None:
    root = _function(tmp_path, body)

    assert violations(root) == []
    [finding] = violations(root, _SELECTED)

    assert codes_at([finding]) == [(_RULE, "app/report.py", _LINE)]
    assert finding.expected == {
        "parameter": "columns",
        "scope": "render",
        "annotation": "Sequence",
        "default": "()",
    }


def test_a_repair_must_preserve_callers_that_forward_none(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        def send(options: Mapping[str, str] | None = None):
            return _payload(options)

        def _payload(options: Mapping[str, str] | None = None):
            return dict({} if options is None else options)
        """,
    )

    [finding] = violations(root, _SELECTED)

    assert finding.expected is not None
    assert finding.expected["scope"] == "_payload"
    assert finding.hint is not None
    assert "Protocol" in finding.hint
    assert "callers and fields that forward None" in finding.hint


@pytest.mark.parametrize(
    "body",
    [
        "return columns",
        "return columns or [1]",
        "return columns or default()",
        "return columns if columns is not None else None",
        "return load(columns) if columns is not None else []",
        "if columns is None:\n    return load()\nreturn columns or []",
        "show(columns or [])\nreturn columns is None",
        "show(columns)\ncolumns = columns or []\nreturn columns",
        "if columns is None:\n    warn()\n    columns = []\nreturn columns",
        "if columns is None:\n    columns = []\nelse:\n    check(columns)\nreturn columns",
        "def inner(columns=None):\n    return columns or []\nreturn inner()",
        "...",
    ],
)
def test_a_parameter_where_none_has_a_meaning_stays_quiet(
    tmp_path: Path, body: str
) -> None:
    root = _function(tmp_path, body)

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "body",
    [
        "columns = columns or []\ncolumns.append('id')",
        "if columns is None:\n    columns = []\ncolumns[0] = 'id'",
        "names = columns or []\nnames += ['id']\nreturn names",
        "names = columns if columns is not None else []\ndel names[0]",
        "with lock:\n    names = columns or []\n    names.extend(more())",
        "if names := columns or []:\n    names.clear()",
    ],
)
def test_a_collection_that_the_function_changes_stays_quiet(
    tmp_path: Path, body: str
) -> None:
    root = _function(tmp_path, body)

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    ("annotation", "suggested", "default"),
    [
        ("Sequence[str] | None", None, "()"),
        ("None | Iterable[str]", None, "()"),
        ("tuple[str, ...] | None", None, "()"),
        ("list | None", "Sequence", "()"),
        ("Optional[dict[str, str]]", "Mapping", "{}"),
        ("Union[Mapping[str, str], None]", None, "{}"),
        ('"set[str] | None"', "collections.abc.Set", "frozenset()"),
        ("cabc.Set[str] | None", None, "frozenset()"),
        ("list[str] | tuple[str, ...] | None", "Sequence", "()"),
    ],
)
def test_the_finding_names_the_immutable_default(
    tmp_path: Path, annotation: str, suggested: str | None, default: str
) -> None:
    root = _function(tmp_path, "return columns or []", annotation=annotation)

    [finding] = violations(root, _SELECTED)

    assert finding.expected is not None
    assert finding.expected["annotation"] == suggested
    assert finding.expected["default"] == default
    assert finding.hint is not None
    assert default in finding.hint


@pytest.mark.parametrize(
    "annotation",
    [
        "list[str]",
        "str | list[str] | None",
        "Columns | None",
        "Annotated[list[str] | None, Query()]",
        "Annotated[list[str], Query()] | None",
    ],
)
def test_other_annotations_stay_quiet(tmp_path: Path, annotation: str) -> None:
    root = _function(tmp_path, "return columns or []", annotation=annotation)

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    ("source", "reported"),
    [
        ("@router.get('/')\ndef render({p}): return columns or []\n", False),
        ("@overload\ndef render({p}): return columns or []\n", False),
        (
            "from contextlib import contextmanager\n"
            "@contextmanager\ndef render({p}): yield columns or []\n",
            True,
        ),
        ("class Report:\n    def render(self, {p}): return columns or []\n", True),
        ("class Report:\n    def __call__(self, {p}): return columns or []\n", False),
        ("def __call__({p}): return columns or []\n", True),
        (
            "class Report:\n    @classmethod\n"
            "    def render(cls, {p}): return columns or []\n",
            True,
        ),
        (
            "class Report(Base):\n    def render(self, {p}): return columns or []\n",
            False,
        ),
        (
            "class Report(Base):\n    def __init__(self, {p}): self.x = columns or []\n",
            True,
        ),
        (
            "class Report(Base):\n    def render(self):\n"
            "        def inner({p}): return columns or []\n        return inner\n",
            True,
        ),
        ("def list(): ...\ndef render({p}): return columns or list()\n", False),
    ],
)
def test_signatures_defined_elsewhere_stay_quiet(
    tmp_path: Path, source: str, reported: bool
) -> None:
    root = _project(
        tmp_path, source.replace("{p}", "*, columns: Sequence[str] | None = None")
    )

    assert bool(violations(root, _SELECTED)) is reported
