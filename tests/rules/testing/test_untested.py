from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

ONLY_TST012 = CheckOptions(select=("tests/missing-mirror-test",))
BEHAVIOUR = "def total(items):\n    return sum(items)\n"


def _project(
    tmp_path: Path, files: dict[str, str], *, tests: str = "{layout: mirror}"
) -> Path:
    config = f"version: 3\nproject:\n  root_packages: [app]\ntests: {tests}\n"
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/billing/__init__.py": "",
            "tests/conftest.py": "",
            **files,
        },
    )


def test_module_with_behaviour_and_no_mirrored_test_is_reported(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, {"app/billing/invoice.py": BEHAVIOUR})

    [found] = violations(root, ONLY_TST012)

    assert (found.code, found.path, found.line) == (
        "tests/missing-mirror-test",
        "app/billing/invoice.py",
        1,
    )
    assert found.expected == {"test_path": "tests/billing/test_invoice.py"}


def test_mirrored_test_covers_the_module(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/billing/invoice.py": BEHAVIOUR,
            "tests/billing/test_invoice.py": "def test_total():\n    assert True\n",
        },
    )

    assert violations(root, ONLY_TST012) == []


def test_test_support_at_the_mirrored_path_is_no_test(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "app/billing/invoice.py": BEHAVIOUR,
            "tests/billing/invoice.py": "def make_invoice():\n    return []\n",
        },
    )

    [found] = violations(root, ONLY_TST012)

    assert found.expected == {"test_path": "tests/billing/test_invoice.py"}


def test_custom_mirror_pattern_decides_the_test_path(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {"app/billing/invoice.py": BEHAVIOUR},
        tests="{layout: mirror, mirror: 'unit/{path}/{module}_test.py'}",
    )

    [found] = violations(root, ONLY_TST012)

    assert found.expected == {"test_path": "tests/unit/billing/invoice_test.py"}


@pytest.mark.parametrize(("suffixes", "reported"), [("true", False), ("false", True)])
def test_topic_test_covers_the_module_only_with_mirror_suffixes(
    tmp_path: Path, suffixes: str, reported: bool
) -> None:
    root = _project(
        tmp_path,
        {
            "app/billing/invoice.py": BEHAVIOUR,
            "tests/billing/test_invoice_rounding.py": "",
        },
        tests=f"{{layout: mirror, mirror_suffixes: {suffixes}}}",
    )

    assert bool(violations(root, ONLY_TST012)) is reported


@pytest.mark.parametrize(
    "source",
    [
        "LIMIT = 3\n",
        "from dataclasses import dataclass\n\n@dataclass\nclass Invoice:\n    total: int\n",
        "from typing import Protocol\n\nclass Store(Protocol):\n"
        '    def save(self) -> None:\n        """Persist."""\n        ...\n',
        "class Store:\n    def save(self) -> None:\n        raise NotImplementedError\n",
    ],
    ids=["constants", "data", "protocol", "abstract-stub"],
)
def test_module_without_behaviour_is_not_reported(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, {"app/billing/invoice.py": source})

    assert violations(root, ONLY_TST012) == []


@pytest.mark.parametrize(
    "path", ["app/billing/__init__.py", "app/__main__.py"], ids=["package", "main"]
)
def test_packages_and_entry_points_are_not_reported(tmp_path: Path, path: str) -> None:
    root = _project(tmp_path, {path: BEHAVIOUR})

    assert violations(root, ONLY_TST012) == []


def test_projects_without_mirror_layout_are_not_reported(tmp_path: Path) -> None:
    root = _project(
        tmp_path, {"app/billing/invoice.py": BEHAVIOUR}, tests="{layout: none}"
    )

    assert violations(root, ONLY_TST012) == []


def test_file_suppression_with_a_reason_keeps_a_deliberately_covered_module(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        {
            "app/billing/invoice.py": BEHAVIOUR,
        },
    )
    path = root / "smelt.yml"
    path.write_text(
        path.read_text()
        + "\nignore: [{rule: tests/missing-mirror-test, paths: [app/billing/invoice.py], reason: Covered by checkout tests}]\n"
    )

    assert violations(root, ONLY_TST012) == []


@pytest.mark.parametrize(
    "architecture",
    ["{wiring: [app.billing.di]}", "{composition_root: [app.billing.di]}"],
)
def test_declared_assembly_modules_need_no_mirrored_test(
    tmp_path: Path, architecture: str
) -> None:
    root = _project(
        tmp_path,
        {
            "app/billing/di.py": "def provide_total():\n    return sum([])\n",
            "app/billing/invoice.py": BEHAVIOUR,
        },
    )
    config = root / "smelt.yml"
    config.write_text(
        config.read_text(encoding="utf-8") + f"architecture: {architecture}\n",
        encoding="utf-8",
    )

    assert [found.path for found in violations(root, ONLY_TST012)] == [
        "app/billing/invoice.py"
    ]


@pytest.mark.parametrize(
    ("tests", "warned"), [("{}", True), ("{layout: mirror}", False)]
)
def test_enabling_the_rule_without_the_mirror_layout_is_a_warning(
    tmp_path: Path, tests: str, warned: bool
) -> None:
    root = _project(tmp_path, {"app/billing/invoice.py": BEHAVIOUR}, tests=tests)
    path = root / "smelt.yml"
    path.write_text(
        path.read_text(encoding="utf-8")
        + "rules: {tests/missing-mirror-test: error}\n",
        encoding="utf-8",
    )

    found = [v for v in violations(root) if v.code == "meta/missing-rule-policy"]

    assert [v.message for v in found] == (
        [
            "rules.tests/missing-mirror-test enables tests/missing-mirror-test "
            "without tests.layout: mirror"
        ]
        if warned
        else []
    )
