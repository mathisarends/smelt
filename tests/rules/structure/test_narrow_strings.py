from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
SELECT = CheckOptions(select=("typing/prefer-narrow-string-parameter",))
COVER = """
class Cover:
    async def open(self, *, confirm: bool = False) -> None:
        await self._move("OPEN", confirm=confirm)

    async def close(self, *, confirm: bool = False) -> None:
        await self._move("CLOSE", confirm=confirm)

    async def stop(self, *, confirm: bool = False) -> None:
        await self._move(command="STOP", confirm=confirm)

    async def _move(self, command: str, *, confirm: bool) -> None:
        if command == "STOP":
            raise ValueError("no stop command")
        await self._set(on=command == "OPEN", confirm=confirm)

    async def _set(self, *, on: bool, confirm: bool) -> None: ...
"""


def _project(tmp_path: Path, source: str, **files: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/cover.py": source,
            **files,
        },
    )


def test_reports_the_cover_command_from_the_issue(tmp_path: Path) -> None:
    root = _project(tmp_path, COVER)

    [finding] = violations(root, SELECT)

    assert (finding.path, finding.line, finding.column) == ("app/cover.py", 11, 27)
    assert finding.message == (
        'command: str of Cover._move only receives "OPEN", "CLOSE" and "STOP"'
        " from its 3 calls"
    )
    assert finding.expected == {
        "class": "Cover",
        "method": "_move",
        "parameter": "command",
        "values": ["OPEN", "CLOSE", "STOP"],
        "call_lines": [3, 6, 9],
        "automatic_rewrite": False,
    }
    assert finding.hint == (
        'If these are the supported values, annotate command with Literal["OPEN",'
        ' "CLOSE", "STOP"] or a StrEnum, and keep the serialized strings.'
    )


@pytest.mark.parametrize(
    "comparison",
    [
        'if command in ("OPEN", "CLOSE"):\n            return',
        'match command:\n            case "OPEN" | "CLOSE":\n                return',
        'if "STOP" != command:\n            return',
    ],
)
def test_reports_membership_match_and_reversed_comparisons(
    tmp_path: Path, comparison: str
) -> None:
    source = f"""
class Cover:
    def open(self) -> None:
        self._move("OPEN")

    def close(self) -> None:
        self._move("CLOSE")

    def stop(self) -> None:
        self._move("STOP")

    def _move(self, command: str) -> None:
        {comparison}
"""
    [finding] = violations(_project(tmp_path, source), SELECT)
    assert finding.expected is not None
    assert finding.expected["values"] == ["OPEN", "CLOSE", "STOP"]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("command: str", 'command: Literal["OPEN", "CLOSE", "STOP"]'),
        ('self._move("OPEN"', "self._move(CoverCommand.OPEN"),
    ],
    ids=["literal-annotation", "enum-member"],
)
def test_accepts_the_repairs(tmp_path: Path, before: str, after: str) -> None:
    header = (
        "from enum import StrEnum\nfrom typing import Literal\n\n\n"
        "class CoverCommand(StrEnum):\n    OPEN = 'OPEN'\n\n"
    )
    source = header + COVER.replace(before, after, 1)
    assert violations(_project(tmp_path, source), SELECT) == []


@pytest.mark.parametrize(
    "edits",
    [
        [('self._move("CLOSE"', "self._move(self.default")],
        [('self._move("CLOSE", confirm=confirm)', "self._move(*self.args)")],
        [
            (
                'self._move("CLOSE", confirm=confirm)',
                'self._move("CLOSE", **self.options)',
            )
        ],
        [
            (
                "    async def _set",
                "    def handler(self):\n        return self._move\n\n    async def _set",
            )
        ],
        [
            ("command: str, *, confirm", 'command: str = "STOP", *, confirm'),
            ('self._move(command="STOP", ', "self._move("),
        ],
        [('self._move(command="STOP"', 'self._move(command="OPEN"')],
        [
            ('if command == "STOP":', "if not command:"),
            ('on=command == "OPEN"', "on=True"),
        ],
        [
            (
                'if command == "STOP":',
                'command = command.upper()\n        if command == "STOP":',
            )
        ],
        [("    async def _move", "    @traced\n    async def _move")],
    ],
    ids=[
        "variable-argument",
        "starred-call",
        "keyword-unpacking",
        "escaped-reference",
        "default-left-to-callee",
        "two-distinct-values",
        "no-literal-comparison",
        "reassigned-parameter",
        "decorated-method",
    ],
)
def test_stays_quiet_when_the_calls_do_not_prove_the_values(
    tmp_path: Path, edits: list[tuple[str, str]]
) -> None:
    source = COVER
    for before, after in edits:
        assert before in source
        source = source.replace(before, after, 1)
    assert violations(_project(tmp_path, source), SELECT) == []


def test_stays_quiet_for_a_method_another_module_may_reach(tmp_path: Path) -> None:
    subclass = "from app.cover import Cover\n\n\nclass Awning(Cover):\n    pass\n"
    foreign = "def wind(cover):\n    cover._move('CLOSE')\n"

    assert (
        violations(_project(tmp_path, COVER, **{"app/awning.py": subclass}), SELECT)
        == []
    )
    assert (
        violations(_project(tmp_path, COVER, **{"app/wind.py": foreign}), SELECT) == []
    )


def test_reads_another_class_with_its_own_method_of_that_name(tmp_path: Path) -> None:
    other = (
        "class Fan:\n    def _move(self, speed: int) -> None: ...\n\n"
        "    def run(self) -> None:\n        self._move(3)\n"
    )

    found = violations(_project(tmp_path, COVER, **{"app/fan.py": other}), SELECT)

    assert [v.path for v in found] == ["app/cover.py"]


@pytest.mark.parametrize(
    "source",
    [
        COVER.replace("_move", "move"),
        COVER.replace(
            "    async def _set",
            "    async def _move(self, command: str) -> None: ...\n\n    async def _set",
        ),
    ],
    ids=["public-method", "defined-twice"],
)
def test_stays_quiet_for_public_and_ambiguous_methods(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), SELECT) == []


def test_ignores_tests(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "tests/test_cover.py": COVER,
        },
    )
    assert violations(root, SELECT) == []
