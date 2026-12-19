from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
SELECT = CheckOptions(select=("modeling/parallel-mapping-fields",))
REGISTRY = """
class Registry:
    def __init__(self) -> None:
        self._devices: dict[str, Device] = {}
        self._device_entries: dict[str, object] = {}
        self._device_live: dict[str, Live] = {}
        self._group_entries: dict[int, Entry] = {}
        self._group_live: dict[int, Live] = {}

    def apply_devices(self, devices, entries) -> None:
        for ieee in self._devices.keys() - devices.keys():
            self._device_live.pop(ieee).detach()
        self._devices = devices
        self._device_entries = entries

    def apply_groups(self, groups) -> None:
        self._group_entries = groups

    def _read_device(self, parsed, entry) -> Device:
        ieee = normalize(parsed)
        known = self._devices.get(ieee)
        if known is not None and self._device_entries.get(ieee) == entry:
            return known
        live = self._device_live.get(ieee)
        if live is None:
            live = self._device_live[ieee] = Live()
        return Device(live)

    def _rebuild_groups(self) -> None:
        for group_id, entry in self._group_entries.items():
            if self._group_live.get(group_id) is None:
                self._group_live[group_id] = Live(entry)
"""
FIELDS = """
class Store:
    def __init__(self) -> None:
        self.a: dict[str, int] = {}
        self.b: dict[str, int] = {}
        self.c: dict[str, int] = {}

"""


def _project(tmp_path: Path, source: str, **files: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/registry.py": source,
            **files,
        },
    )


def test_reports_the_registry_fields_that_change_together(tmp_path: Path) -> None:
    root = _project(tmp_path, REGISTRY)

    [finding] = violations(root, SELECT)

    assert (finding.path, finding.line, finding.column) == ("app/registry.py", 3, 9)
    assert finding.message == (
        "_devices and _device_entries of Registry use the same key in _read_device,"
        " and the same methods change them"
    )
    assert finding.expected == {
        "class": "Registry",
        "fields": [
            {"name": "_devices", "line": 3},
            {"name": "_device_entries", "line": 4},
        ],
        "accesses": [
            {"field": "_devices", "method": "_read_device", "key": "ieee", "line": 20},
            {
                "field": "_device_entries",
                "method": "_read_device",
                "key": "ieee",
                "line": 21,
            },
        ],
        "changed_in": ["apply_devices"],
        "automatic_rewrite": False,
    }


@pytest.mark.parametrize(
    ("methods", "fields"),
    [
        (
            "    def merge(self, payload, at):\n"
            "        for key, value in payload.items():\n"
            "            self.a[key] = value\n"
            "            self.b[key] = at\n",
            ["a", "b"],
        ),
        (
            "    def add(self, key, value):\n"
            "        self.a[key], self.b[key] = value\n\n"
            "    def drop(self, key):\n"
            "        self.a.pop(key, None)\n"
            "        del self.b[key]\n",
            ["a", "b"],
        ),
        (
            "    def load(self, rows):\n"
            "        self.a, self.b = rows\n\n"
            "    def pairs(self):\n"
            "        return [(value, self.b[key]) for key, value in self.a.items()]\n",
            ["a", "b"],
        ),
        (
            "    def add(self, key, value):\n"
            "        self.a[key] = self.b[key] = self.c[key] = value\n\n"
            "    def read(self, key):\n"
            "        return self.a[key], self.b[key]\n",
            ["a", "b", "c"],
        ),
    ],
    ids=["set", "set-and-remove", "replace", "one-finding-for-three-fields"],
)
def test_reports_fields_with_equal_changes(
    tmp_path: Path, methods: str, fields: list[str]
) -> None:
    root = _project(tmp_path, FIELDS + methods)

    [finding] = violations(root, SELECT)

    assert finding.expected is not None
    assert [item["name"] for item in finding.expected["fields"]] == fields


def test_reads_annotations_in_the_class_body_and_aliases(tmp_path: Path) -> None:
    source = (
        "type Table = dict[str, int]\n\n\n"
        "@dataclass\n"
        "class Store:\n"
        "    a: Table\n"
        "    b: Table\n\n"
        "    def add(self, key: str) -> None:\n"
        "        self.a[key] = 1\n"
        "        self.b[key] = 2\n"
    )
    root = _project(tmp_path, source)

    [finding] = violations(root, SELECT)

    assert finding.line == 6


@pytest.mark.parametrize(
    "methods",
    [
        "    def get(self, key):\n"
        "        if key in self.a:\n"
        "            return self.a[key]\n"
        "        self.b[key] = 1\n"
        "        self.a[key] = self.b.pop(key)\n",
        "    def get(self, key):\n"
        "        self.a.setdefault(key, 1)\n"
        "        self.b[key] = 2\n",
        "    def add(self, key):\n"
        "        self.a[key] = self.b[key] = 1\n\n"
        "    def forget(self, key):\n"
        "        del self.a[key]\n",
        "    def read(self, key):\n        return self.a[key], self.b[key]\n",
        "    def add(self, key, other):\n"
        "        self.a[key] = 1\n"
        "        self.b[other] = 1\n",
        "    def add(self, key):\n"
        "        self.a[key] = 1\n"
        "        key = key.lower()\n"
        "        self.b[key] = 1\n",
        "    def finish(self):\n"
        "        for key, item in self.a.items():\n"
        "            use(item)\n"
        "        for key, item in self.b.items():\n"
        "            use(item)\n"
        "        self.a = self.b = {}\n",
        "    def add(self, key, other):\n"
        "        other.a[key] = 1\n"
        "        other.b[key] = 1\n",
    ],
    ids=[
        "cache-and-inflight",
        "setdefault",
        "one-field-forgotten",
        "never-changed",
        "different-keys",
        "rebound-key",
        "independent-loops-with-one-spelling",
        "other-receiver",
    ],
)
def test_ignores_independent_fields(tmp_path: Path, methods: str) -> None:
    root = _project(tmp_path, FIELDS + methods)

    assert violations(root, SELECT) == []


def test_ignores_fields_that_are_not_annotated_as_mappings(tmp_path: Path) -> None:
    source = (
        "class Store:\n"
        "    def __init__(self) -> None:\n"
        "        self.a: dict[int, int] = {}\n"
        "        self.b: list[int] = [0]\n"
        "        self.c = {}\n\n"
        "    def add(self, key: int) -> None:\n"
        "        self.a[key] = self.b[key] = self.c[key] = 1\n"
    )
    root = _project(tmp_path, source)

    assert violations(root, SELECT) == []


def test_ignores_tests(tmp_path: Path) -> None:
    root = _project(tmp_path, "", **{"tests/test_registry.py": REGISTRY})

    assert violations(root, SELECT) == []
