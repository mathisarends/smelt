from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "complexity/excess-branch-statements"
SELECT = CheckOptions(select=(RULE,))
CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
HANDLER = "def handle(order):\n"


def _steps(count: int, *, depth: int) -> str:
    indent = "    " * depth
    return "".join(f"{indent}step_{index} = {index}\n" for index in range(count))


def test_reports_a_branch_over_the_default_limit_only_when_selected(
    tmp_path: Path,
) -> None:
    source = (
        HANDLER + "    if order.paid:\n" + _steps(11, depth=2) + "    return None\n"
    )
    root = _project(tmp_path, source)
    assert violations(root) == []
    [finding] = violations(root, SELECT)
    assert (finding.code, finding.severity) == (RULE, Severity.HINT)
    assert finding.message == "Too many statements in one `if` branch (11 > 10)"
    assert (finding.line, finding.column, finding.end_line, finding.end_column) == (
        2,
        5,
        2,
        18,
    )
    assert finding.expected == {
        "count": 11,
        "max_branch_statements": 10,
        "branch": "if",
        "automatic_rewrite": False,
    }
    assert finding.fix is None


@pytest.mark.parametrize(
    ("keyword", "source", "line"),
    [
        pytest.param(
            "elif",
            HANDLER
            + "    if order.paid:\n        pass\n    elif order.void:\n"
            + _steps(11, depth=2),
            4,
            id="elif",
        ),
        pytest.param(
            "else",
            HANDLER
            + "    if order.paid:\n        pass\n    else:\n"
            + _steps(11, depth=2),
            4,
            id="else",
        ),
        pytest.param(
            "else",
            HANDLER
            + "    if order.paid:\n        pass\n    elif order.void:\n        pass\n"
            + "    else:\n"
            + _steps(11, depth=2),
            6,
            id="else-after-elif",
        ),
        pytest.param(
            "case",
            HANDLER
            + "    match order.kind:\n        case 'gift' if order.paid:\n"
            + _steps(11, depth=3),
            3,
            id="match-case",
        ),
        pytest.param(
            "if",
            "class Desk:\n    async def handle(self, order):\n        if order.paid:\n"
            + _steps(11, depth=3),
            3,
            id="async-method",
        ),
        pytest.param(
            "if",
            "if ENABLED:\n    def handle(order):\n        if order.paid:\n"
            + _steps(11, depth=3),
            3,
            id="function-in-module-level-branch",
        ),
    ],
)
def test_reports_every_kind_of_branch_in_a_function(
    tmp_path: Path, keyword: str, source: str, line: int
) -> None:
    [finding] = violations(_project(tmp_path, source), SELECT)
    assert finding.line == line
    assert finding.expected is not None
    assert (finding.expected["branch"], finding.expected["count"]) == (keyword, 11)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            HANDLER + "    if order.paid:\n" + _steps(10, depth=2),
            id="exactly-at-the-limit",
        ),
        pytest.param("if ENABLED:\n" + _steps(11, depth=1), id="module-level-branch"),
        pytest.param(
            "class Desk:\n    if ENABLED:\n" + _steps(11, depth=2),
            id="class-level-branch",
        ),
        pytest.param(
            HANDLER
            + "    class Desk:\n        if ENABLED:\n"
            + _steps(11, depth=3)
            + "    return Desk\n",
            id="class-level-branch-in-a-function",
        ),
        pytest.param(
            HANDLER + "    for item in order.items:\n" + _steps(11, depth=2),
            id="for-body",
        ),
        pytest.param(
            HANDLER + "    while order.open:\n" + _steps(11, depth=2), id="while-body"
        ),
        pytest.param(
            HANDLER
            + "    for item in order.items:\n        pass\n    else:\n"
            + _steps(11, depth=2),
            id="loop-else",
        ),
        pytest.param(
            HANDLER + "    with order.lock:\n" + _steps(11, depth=2), id="with-body"
        ),
        pytest.param(
            HANDLER
            + "    try:\n"
            + _steps(11, depth=2)
            + "    except ValueError:\n"
            + _steps(11, depth=2)
            + "    else:\n"
            + _steps(11, depth=2)
            + "    finally:\n"
            + _steps(11, depth=2),
            id="try-clauses",
        ),
        pytest.param(
            HANDLER
            + "    if order.paid:\n        def settle():\n"
            + _steps(11, depth=3)
            + "        return settle\n",
            id="nested-function",
        ),
        pytest.param(
            HANDLER
            + "    if order.paid:\n        class Receipt:\n"
            + _steps(11, depth=3)
            + "        return Receipt\n",
            id="nested-class",
        ),
    ],
)
def test_leaves_short_branches_and_other_blocks_alone(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), SELECT) == []


def test_counts_nested_statements_and_reports_a_long_nested_branch_too(
    tmp_path: Path,
) -> None:
    source = (
        HANDLER
        + """\
    if order.paid:
        for item in order.items:
            try:
                reserve(item)
            except LookupError:
                skip(item)
            else:
                pack(item)
            finally:
                release(item)
        with order.lock:
            settle(order)
        while order.open:
            close(order)
        match order.kind:
            case "gift":
                wrap(order)
        if order.express:
"""
        + _steps(11, depth=3)
        + "        elif order.fragile:\n            pad(order)\n"
    )
    found = violations(_project(tmp_path, source), SELECT)
    assert [
        (v.line, v.expected["branch"], v.expected["count"]) for v in found if v.expected
    ] == [(2, "if", 25), (19, "if", 11)]


def test_limits_inherit_severity_and_respect_scope_and_suppression(
    tmp_path: Path,
) -> None:
    source = HANDLER + "    if order.paid:\n" + _steps(4, depth=2)
    root = _project(
        tmp_path,
        source,
        f"""\
rules:
  {RULE}: {{severity: warning, max: 3}}
overrides:
  - match: app.roomy
    rules: {{{RULE}: {{max: 4}}}}
  - match: app.tight
    rules: {{{RULE}: {{max: 1}}}}
  - match: app.quiet
    rules: {{{RULE}: off}}
""",
    )
    write_project(
        root,
        {
            "app/roomy/__init__.py": source,
            "app/tight/__init__.py": source,
            "app/quiet/__init__.py": source,
            "app/legacy.py": source.replace(
                "paid:", f"paid:  # smelt: ignore[{RULE}] -- one settlement step"
            ),
            "tests/test_model.py": source,
        },
    )
    assert {
        (v.path, v.severity, v.expected["max_branch_statements"])
        for v in violations(root)
        if v.expected
    } == {
        ("app/model.py", Severity.WARNING, 3),
        ("app/tight/__init__.py", Severity.WARNING, 1),
    }


def test_rejects_zero_statements(tmp_path: Path) -> None:
    root = _project(tmp_path, "", f"rules: {{{RULE}: {{severity: hint, max: 0}}}}\n")
    with pytest.raises(ConfigError, match="max must be at least 1"):
        violations(root)


def _project(tmp_path: Path, source: str, policy: str = "") -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG + policy,
            "app/__init__.py": "",
            "app/model.py": source + "\n",
        },
    )
