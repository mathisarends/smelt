from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

TERMS = "complexity/excess-boolean-terms"
NESTING = "complexity/excess-boolean-nesting"
BOTH = CheckOptions(select=(TERMS, NESTING))
CONFIG = "version: 4\nproject: {root_packages: [app]}\n"


@pytest.mark.parametrize(
    "source",
    [
        "if a and b and c and d and e and f: pass",
        "if ready: pass\nelif a or b or c or d or e or f: pass",
        "while not (a or b or c or d or e or f): break",
        "value = x if a and b and c and d and e and f else y",
        "match data:\n    case item if a or b or c or d or e or f: pass",
        "def valid() -> bool:\n    return a and b and c and d and e and f",
        "async def valid() -> 'bool':\n    return bool(a and b and c and d and e and f)",
    ],
)
def test_counts_terms_in_decision_positions(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)
    assert violations(root) == []
    [finding] = violations(root, BOTH)
    assert (finding.code, finding.severity) == (TERMS, Severity.HINT)
    assert finding.expected is not None
    assert finding.expected["count"] == 6
    assert finding.expected["max_boolean_terms"] == 5
    assert finding.fix is None


def test_reports_each_metric_once_on_the_same_multiline_condition(
    tmp_path: Path,
) -> None:
    source = "if (\n    a and not (b or (c and (d or e)))\n    and f\n): pass\n"
    root = _project(tmp_path, source)
    found = violations(root, BOTH)
    assert len(found) == 2
    assert {v.code: v.expected["count"] for v in found if v.expected} == {
        TERMS: 6,
        NESTING: 3,
    }
    assert {(v.line, v.column, v.end_line, v.end_column) for v in found} == {
        (2, 5, 3, 10)
    }
    [finding] = violations(root, CheckOptions(select=(NESTING,)))
    assert finding.expected is not None
    assert finding.expected["max_boolean_nesting"] == 1
    assert finding.fix is None


def test_nesting_counts_switches_on_one_path_even_with_repeated_operators(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, "if a or (b or (c and not (d or e))): pass")
    [finding] = violations(root, BOTH)
    assert finding.code == NESTING
    assert finding.expected is not None
    assert finding.expected["count"] == 2


@pytest.mark.parametrize(
    "source",
    [
        "if a and b and c and d and e: pass",
        "if (a or b) and (c or d): pass",
        "if (a and b) and (c and (d and e)): pass",
        "if a and check(b or (c and (d or e))): pass",
        "if 1 < x < 5 and b and c and d and e: pass",
        "value = a or b or c or d or e or fallback",
        "values = [x for x in xs if a and (b or (c and d))]",
        "def choose() -> str:\n    return a or b or c or d or e or f",
        "def outer() -> bool:\n    def inner():\n        return a or b or c or d or e or f",
    ],
)
def test_leaves_simple_conditions_and_value_expressions_alone(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), BOTH) == []


def test_restores_outer_return_annotation_and_checks_independent_tests(
    tmp_path: Path,
) -> None:
    source = """\
def outer() -> bool:
    def inner() -> str:
        return a or b or c or d or e or f
    return a or b or c or d or e or f

if a and (b or (c and (x if d and (e or (f and g)) else y))): pass
"""
    found = violations(_project(tmp_path, source), BOTH)
    assert sorted((v.code, v.line) for v in found) == [
        (NESTING, 6),
        (NESTING, 6),
        (TERMS, 4),
    ]


def test_limits_inherit_severity_and_respect_scope_and_suppression(
    tmp_path: Path,
) -> None:
    source = "if a and (b or c): pass\n"
    root = _project(
        tmp_path,
        source,
        f"""\
rules:
  {TERMS}: {{severity: warning, max: 2}}
  {NESTING}: {{severity: error, max: 1}}
overrides:
  - match: app.nested
    rules:
      {TERMS}: {{max: 3}}
      {NESTING}: {{max: 0}}
  - match: app.quiet
    rules: {{{TERMS}: off}}
""",
    )
    write_project(
        root,
        {
            "app/nested/__init__.py": source,
            "app/quiet/__init__.py": source,
            "app/legacy.py": f"if a and (b or c): pass  # smelt: ignore[{TERMS}] -- fixed protocol\n",
            "tests/test_model.py": source,
        },
    )
    assert {(v.code, v.path, v.severity) for v in violations(root)} == {
        (TERMS, "app/model.py", Severity.WARNING),
        (NESTING, "app/nested/__init__.py", Severity.ERROR),
    }


def test_rejects_zero_terms(tmp_path: Path) -> None:
    root = _project(tmp_path, "", f"rules: {{{TERMS}: {{severity: hint, max: 0}}}}\n")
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
