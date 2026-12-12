from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 2\nproject: {root_packages: [app]}\n"
SELECT = CheckOptions(select=("complexity/forbidden-nested-conditional",))


@pytest.mark.parametrize(
    "expression",
    [
        "first if a else second if b else third if c else last",
        "(first if a else second) if b else last",
        "(\n    first if a\n    else second if b\n    else last\n)",
    ],
)
def test_reports_once_at_outermost_direct_nesting(
    tmp_path: Path, expression: str
) -> None:
    root = _project(tmp_path, f"value = {expression}\n")

    (finding,) = violations(root, SELECT)

    assert (finding.code, finding.path) == (
        "complexity/forbidden-nested-conditional",
        "app/model.py",
    )
    assert finding.column == (5 if expression.startswith("(\n") else 9)
    assert finding.line == (2 if expression.startswith("(\n") else 1)
    assert finding.severity == Severity.HINT
    assert finding.expected == {"automatic_rewrite": False}


@pytest.mark.parametrize(
    "expression",
    [
        "supplied if supplied is not None else default",
    ],
)
def test_accepts_separate_simple_conditionals(tmp_path: Path, expression: str) -> None:
    assert violations(_project(tmp_path, f"value = {expression}\n"), SELECT) == []


def test_reports_independent_nested_expression_inside_lambda(tmp_path: Path) -> None:
    root = _project(
        tmp_path, "value = (lambda: a if x else b if y else c) if z else d\n"
    )

    (finding,) = violations(root, SELECT)

    assert (finding.line, finding.column) == (1, 18)


def test_supports_opt_in_package_overrides_and_suppression(tmp_path: Path) -> None:
    source = "value = a if x else b if y else c\n"
    root = _project(tmp_path, source)
    assert not any(
        item.code == "complexity/forbidden-nested-conditional"
        for item in violations(root)
    )

    (root / "smelt.yml").write_text(
        CONFIG
        + "rules: {complexity/forbidden-nested-conditional: warning}\n"
        + "style:\n  overrides:\n    quiet:\n      match: app.quiet\n"
        + "      rules: {complexity/forbidden-nested-conditional: off}\n",
        encoding="utf-8",
    )
    write_project(
        root,
        {
            "app/quiet/__init__.py": source,
            "app/intentional.py": source.rstrip()
            + "  # smelt: ignore[complexity/forbidden-nested-conditional] -- preserve compact generated dispatch\n",
        },
    )

    (finding,) = violations(root)
    assert (finding.code, finding.path, finding.severity) == (
        "complexity/forbidden-nested-conditional",
        "app/model.py",
        Severity.WARNING,
    )


def _project(tmp_path: Path, source: str) -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": CONFIG, "app/__init__.py": "", "app/model.py": source},
    )
