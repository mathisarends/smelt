from pathlib import Path

from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

_RULE = "complexity/repeated-numeric-factor"
_SELECT = CheckOptions(select=(_RULE,))
_CONFIG = "version: 4\nproject: {root_packages: [app], test_roots: [tests]}\n"


def test_groups_connected_expressions_by_factor_and_definition(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                class First:
                    def convert(self, x):
                        return x * 1_000 * 1000, x / 0.5
                class Second:
                    async def convert(self, y):
                        return pair(1000 // y, y / 1000), (0.50 * y, y / 5e-1)
                """,
        },
    )
    assert violations(root) == []
    first, second = violations(root, _SELECT)
    assert (first.line, first.column, first.severity) == (3, 20, Severity.HINT)
    assert first.fix is None
    assert first.expected == {
        "value": "1000",
        "expression_count": 3,
        "functions": [
            {"name": "First.convert", "line": 2},
            {"name": "Second.convert", "line": 5},
        ],
        "locations": [
            {"line": 3, "column": 20},
            {"line": 6, "column": 21},
            {"line": 6, "column": 36},
        ],
    }
    assert second.expected is not None
    assert second.expected["value"] == "0.5"
    assert second.expected["expression_count"] == 3


def test_nested_owners_and_large_integers_remain_distinct(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                def outer(x):
                    def inner(y):
                        return y * 9_007_199_254_740_993, y * 9007199254740992
                    return x / 9007199254740993, x * 9007199254740993, x * 9007199254740992
                """,
        },
    )
    [found] = violations(root, _SELECT)
    assert found.expected is not None
    assert found.expected["value"] == "9007199254740993"
    assert found.expected["functions"] == [
        {"name": "outer", "line": 1},
        {"name": "outer.inner", "line": 2},
    ]
    assert found.expected["expression_count"] == 3


def test_repetitions_below_threshold_and_non_factors_are_ignored(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                RATE = 1024
                limit = 5 * 1024
                def first(x=3 * 1024):
                    small = x * 2, x / 1, x * 0, x * True
                    same = x * 7, x * 7, x * 7
                    return 5 * 1024 * 1024, x * 0.5 + 0.5 * x
                def second(y=4 * 1024):
                    small = y * 2, y / 1, y * 0, y * True
                    again = y * 2.0, y / 1.0, y * 0.0, y * True
                    if y > 1024:
                        return y * RATE + 1024, y / 0.5
                    return 3 * 1024 * 1024
                """,
            "app/other.py": "def third(z): return z / 1024\n",
            "tests/test_units.py": """\
                def first(x): return x / 1024
                def second(x): return x / 1024, x * 1024
                """,
        },
    )
    assert violations(root, _SELECT) == []


def test_configured_severity_and_suppression_on_first_literal(tmp_path: Path) -> None:
    source = "def a(x): return x * 60\ndef b(y): return y / 60, y // 60\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG + f"rules: {{{_RULE}: warning}}\n",
            "app/__init__.py": source,
            "app/other.py": source.replace(
                "x * 60", f"x * 60  # smelt: ignore[{_RULE}] -- unrelated units"
            ),
        },
    )
    [found] = violations(root)
    assert (found.path, found.severity) == ("app/__init__.py", Severity.WARNING)
