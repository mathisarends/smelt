from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

REPAIR = "Show usage in docs/."
CONFIG = f"""\
version: 5
project:
  root_packages: [app]
  exclude: {{"vendor/**": Copied upstream sources.}}
  forbidden_directories:
    examples: {REPAIR}
"""


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param("examples/demo.py", "examples", id="outside-source-roots"),
        pytest.param("examples/README.md", "examples", id="without-python"),
        pytest.param("app/examples/demo.py", "app/examples", id="package"),
        pytest.param("tests/examples/case.json", "tests/examples", id="test-root"),
        pytest.param("examples/a/examples/demo.py", "examples", id="outermost"),
    ],
)
def test_forbidden_directory_is_reported_once_with_the_configured_repair(
    tmp_path: Path, path: str, expected: str
) -> None:
    write_project(tmp_path, {"smelt.yml": CONFIG, "app/__init__.py": "", path: ""})

    [finding] = [
        found
        for found in violations(tmp_path)
        if found.code == "layout/forbidden-directory"
    ]

    assert (finding.path, finding.line, finding.hint) == (expected, None, REPAIR)


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("app/examples.py", id="module"),
        pytest.param("docs/examples.md", id="document"),
        pytest.param("app/usage_examples/demo.py", id="part-of-a-name"),
        pytest.param("vendor/examples/demo.py", id="excluded"),
        pytest.param("node_modules/tool/examples/demo.js", id="tool-directory"),
    ],
)
def test_other_paths_are_allowed(tmp_path: Path, path: str) -> None:
    write_project(tmp_path, {"smelt.yml": CONFIG, "app/__init__.py": "", path: ""})

    outcome = check(tmp_path, CheckOptions(select=("layout/forbidden-directory",)))

    assert outcome.report.violations == ()


def test_directory_without_files_is_allowed(tmp_path: Path) -> None:
    write_project(tmp_path, {"smelt.yml": CONFIG, "app/__init__.py": ""})
    (tmp_path / "examples").mkdir()

    assert violations(tmp_path) == []


def test_ignore_entry_permits_one_directory(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + "ignore:\n"
            + "  - {rule: layout/forbidden-directory, paths: [tests/examples], reason: Read by a tool.}\n",
            "app/__init__.py": "",
            "examples/demo.md": "",
            "tests/examples/case.json": "",
        },
    )

    assert [finding.path for finding in violations(tmp_path)] == ["examples"]


def test_check_path_selects_the_directory(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "docs/examples/demo.md": "",
            "examples/demo.md": "",
        },
    )

    report = check(tmp_path, CheckOptions(paths=("examples",))).report

    assert [finding.path for finding in report.violations] == ["examples"]
