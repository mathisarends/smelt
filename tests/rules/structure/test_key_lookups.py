from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
SELECT = CheckOptions(select=("modeling/excess-literal-key-lookups",))
POWER = """
class Mapper:
    def __init__(self) -> None:
        self.illuminance: dict[str | None, dict[str, Numeric]] = {}
        self.power: dict[str | None, dict[str, Numeric]] = {}

    def finish(self) -> None:
        for endpoint, found in self.illuminance.items():
            self.add(Illuminance(found["illuminance"], endpoint))
        for endpoint, found in self.power.items():
            self.add(
                PowerMeter(
                    endpoint=endpoint,
                    access=union_access(found.values()),
                    power_key=key_of(found.get("power")),
                    energy_key=key_of(found.get("energy")),
                    voltage_key=key_of(found.get("voltage")),
                    current_key=key_of(found.get("current")),
                )
            )
"""
CLIMATE = """
def control(endpoint: str, features: list[Feature]) -> Climate:
    numbers = {e.name: e for e in features if isinstance(e, Numeric)}
    modes = {e.name: e for e in features if isinstance(e, Enum)}
    return Climate(
        endpoint=endpoint,
        local_sensor=numbers.get("local_temperature"),
        heating=numbers.get("occupied_heating") or numbers.get("current_heating"),
        cooling=numbers.get("occupied_cooling"),
        mode=modes.get("system_mode"),
        state=modes.get("running_state"),
        preset=modes.get("preset"),
    )
"""
CALL = 'Place(name=row.get("name"), lat=row.get("lat"), lon=row.get("lon"))'


def _project(tmp_path: Path, source: str, **files: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/mapping.py": source,
            **files,
        },
    )


def test_reports_the_power_meter_from_the_issue(tmp_path: Path) -> None:
    root = _project(tmp_path, POWER)

    [finding] = violations(root, SELECT)

    assert (finding.path, finding.line, finding.column) == ("app/mapping.py", 11, 17)
    assert finding.message == (
        "4 arguments of PowerMeter read fixed keys from found with get()"
    )
    assert finding.expected == {
        "callee": "PowerMeter",
        "arguments": 4,
        "receivers": [
            {
                "name": "found",
                "evidence": "loop",
                "keys": ["power", "energy", "voltage", "current"],
                "lookups": [
                    {"argument": "power_key", "key": "power", "line": 14},
                    {"argument": "energy_key", "key": "energy", "line": 15},
                    {"argument": "voltage_key", "key": "voltage", "line": 16},
                    {"argument": "current_key", "key": "current", "line": 17},
                ],
            }
        ],
        "automatic_rewrite": False,
    }


def test_groups_both_climate_mappings_into_one_finding(tmp_path: Path) -> None:
    root = _project(tmp_path, CLIMATE)

    [finding] = violations(root, SELECT)

    assert finding.message == (
        "6 arguments of Climate read fixed keys from numbers and modes with get()"
    )
    assert finding.expected is not None
    assert [
        (item["name"], item["evidence"], item["keys"])
        for item in finding.expected["receivers"]
    ] == [
        (
            "numbers",
            "comprehension",
            [
                "local_temperature",
                "occupied_heating",
                "current_heating",
                "occupied_cooling",
            ],
        ),
        ("modes", "comprehension", ["system_mode", "running_state", "preset"]),
    ]


@pytest.mark.parametrize(
    ("source", "evidence"),
    [
        (f"def f(row: dict[str, object]):\n    return {CALL}\n", "annotation"),
        (
            "from collections.abc import Mapping\n\n"
            f"def f(row: Mapping[str, object] | None):\n    return {CALL}\n",
            "annotation",
        ),
        (
            f"type Row = dict[str, object]\n\ndef f(row: Row):\n    return {CALL}\n",
            "annotation",
        ),
        (
            f"def f(raw):\n    row: dict[str, object] = load(raw)\n    return {CALL}\n",
            "annotation",
        ),
        (
            "def f(row: dict[str, object] | None = None):\n"
            f"    if row is None:\n        row = {{}}\n    return {CALL}\n",
            "annotation",
        ),
        (f'def f(a):\n    row = {{"name": a}}\n    return {CALL}\n', "display"),
        (f"def f(pairs):\n    row = dict(pairs)\n    return {CALL}\n", "constructor"),
        (
            "def f(rows: dict[int, dict[str, object]]):\n"
            f"    for row in rows.values():\n        yield {CALL}\n",
            "loop",
        ),
    ],
)
def test_accepts_each_kind_of_mapping_evidence(
    tmp_path: Path, source: str, evidence: str
) -> None:
    root = _project(tmp_path, source)

    [finding] = violations(root, SELECT)

    assert finding.expected is not None
    assert [item["evidence"] for item in finding.expected["receivers"]] == [evidence]


@pytest.mark.parametrize(
    "source",
    [
        f"def f(row):\n    return {CALL}\n",
        f"def f(row: Client):\n    return {CALL}\n",
        f"from typing import Any\n\ndef f(row: Any):\n    return {CALL}\n",
        f"import json\n\ndef f(raw):\n    row = json.loads(raw)\n    return {CALL}\n",
        "from typing import TypedDict\n\n"
        "class Row(TypedDict, total=False):\n    name: str\n\n"
        f"def f(row: Row):\n    return {CALL}\n",
        f"def f(**row: object):\n    return {CALL}\n",
        "def f(row: dict[str, object], client):\n"
        f"    row = client.refresh(row)\n    return {CALL}\n",
        "def f(rows: dict[int, Row]):\n"
        f"    for row in rows.values():\n        yield {CALL}\n",
    ],
    ids=[
        "unannotated",
        "other-class",
        "any",
        "json",
        "typed-dict",
        "keyword-arguments",
        "rebound-without-evidence",
        "loop-over-other-values",
    ],
)
def test_requires_evidence_for_a_mapping(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, source)

    assert violations(root, SELECT) == []


@pytest.mark.parametrize(
    "call",
    [
        'Place(name=row.get("name"), lat=row.get("lat"), lon=0)',
        'Place(a=row.get("name"), b=row.get("name"), c=row.get("name"))',
        'Place(a=row.get("a") or row.get("b") or row.get("c"), b=row.get("d"), c=0)',
        'Place(name=row["name"], lat=row["lat"], lon=row["lon"])',
        "Place(name=row.get(key), lat=row.get(key), lon=row.get(key))",
        'Place(row.get("name"), row.get("lat"), row.get("lon"))',
        'Place(name=row.get("name"), lat=row.get("lat"), lon=other.get("lon"))',
        'Place(a=lambda: row.get("a"), b=[row.get("b") for _ in key], c=row.get("c"))',
        'Place(a=Point(x=row.get("x"), y=row.get("y")), b=row.get("b"), c=0)',
    ],
    ids=[
        "two-arguments",
        "repeated-key",
        "two-arguments-with-alternatives",
        "subscripts",
        "dynamic-keys",
        "positional",
        "two-receivers-below-the-threshold",
        "nested-scopes",
        "nested-call",
    ],
)
def test_ignores_calls_below_the_threshold(tmp_path: Path, call: str) -> None:
    source = (
        "def f(row: dict[str, object], other: dict[str, object], key: str):\n"
        f"    return {call}\n"
    )
    root = _project(tmp_path, source)

    assert violations(root, SELECT) == []


def test_accepts_the_record_from_the_issue(tmp_path: Path) -> None:
    source = (
        "def meter(found: dict[str, Numeric]) -> PowerMeter:\n"
        "    features = PowerFeatures.model_validate(found)\n"
        "    return PowerMeter(\n"
        "        power_key=key_of(features.power),\n"
        "        energy_key=key_of(features.energy),\n"
        "        voltage_key=key_of(features.voltage),\n"
        "    )\n"
    )
    root = _project(tmp_path, source)

    assert violations(root, SELECT) == []


def test_ignores_tests(tmp_path: Path) -> None:
    root = _project(tmp_path, "", **{"tests/test_mapping.py": CLIMATE})

    assert violations(root, SELECT) == []
