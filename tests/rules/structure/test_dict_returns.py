from pathlib import Path

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project


def test_fixed_key_returns_keep_named_types_and_wire_formats_quiet(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 2
                project: {root_packages: [app]}
                rules: {typing/anonymous-dict-type: hint}
                style:
                  overrides:
                    wire: {match: app.wire, rules: {typing/anonymous-dict-type: off}}
                """,
            "app/__init__.py": "",
            "app/records.py": """\
                from typing import TypedDict, override as replaces

                class Totals(TypedDict):
                    orders: int
                    units: int
                    cents: int

                def totals() -> dict[str, int]:
                    return {"orders": 3, "units": 4, "cents": 1500}

                def named() -> Totals:
                    return {"orders": 3, "units": 4, "cents": 1500}

                def by_id(rows):
                    return {row.id: row for row in rows}

                def to_dict():
                    return {"orders": 3, "units": 4, "cents": 1500}

                def merged(extra):
                    return {"orders": 3, "units": 4, "cents": 1500, **extra}

                class Handler:
                    @replaces
                    def fields(self) -> dict[str, int]:
                        return {"orders": 3, "units": 4, "cents": 1500}
                """,
            "app/wire/__init__.py": "def payload(): return {'a': 1, 'b': 2, 'c': 3}\n",
        },
    )
    found = violations(root, CheckOptions(select=("TYP009",)))
    assert codes_at(found) == [("TYP009", "app/records.py", 9)]
    assert found[0].expected == {
        "keys": ["cents", "orders", "units"],
        "count": 3,
        "min_keys": 3,
    }


def test_fixed_key_threshold_counts_distinct_keys(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nproject: {root_packages: [app]}\n"
            "style: {anonymous_dict_min_keys: 2}\nrules: {typing/anonymous-dict-type: hint}\n",
            "app/__init__.py": "def record(): return {'a': 1, 'b': 2}\ndef duplicate(): return {'a': 1, 'a': 2}\n",
        },
    )
    assert codes_at(violations(root, CheckOptions(select=("TYP009",)))) == [
        ("TYP009", "app/__init__.py", 1)
    ]
