from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "docs/excess-document-words"
CONFIG = """\
version: 4
project:
  root_packages: [app]
  exclude:
    "vendor/**": External documentation.
docs:
  budgets:
    README.md: 2
    "**/SKILL.md": 3
    "docs/*.md": 5
    docs/details.md: 1
"""


def test_budgets_measure_matching_files_once(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "README.md": "one two\nthree",
            "app/README.md": "not the root readme",
            "SKILL.md": "one two three",
            ".agents/skills/run/SKILL.md": "one two three four",
            "docs/details.md": "two words",
            "docs/guide.md": "one two three four five",
            "docs/nested/guide.md": "a longer guide in a subdirectory",
            "vendor/SKILL.md": "outside the project scope",
            "node_modules/demo/SKILL.md": "outside the project scope",
        },
    )

    report = check(tmp_path).report

    assert [(v.code, v.path) for v in report.violations] == [
        (RULE, ".agents/skills/run/SKILL.md"),
        (RULE, "README.md"),
        (RULE, "docs/details.md"),
    ]
    assert report.violations[-1].expected == {
        "pattern": "docs/details.md",
        "max_words": 1,
        "words": 2,
        "word_edges": [0],
    }


def test_document_and_instruction_budgets_measure_different_things(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + "    CLAUDE.md: 1\n    AGENTS.md: 0\n"
            + "rules: {docs/excess-instruction-words: {max: 2}}\n",
            "app/__init__.py": "",
            "CLAUDE.md": "@AGENTS.md",
            "AGENTS.md": "two words",
        },
    )

    report = check(tmp_path).report

    assert report.checked_files == 3
    assert [(v.code, v.path) for v in report.violations] == [
        (RULE, "AGENTS.md"),
        ("docs/excess-instruction-words", "CLAUDE.md"),
    ]


@pytest.mark.parametrize("severity", ["warning", "off"])
def test_scoped_document_check_respects_severity(tmp_path: Path, severity: str) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG + f"rules:\n  {RULE}: {severity}\n",
            "app/__init__.py": "",
            "README.md": "a short readme",
            "docs/details.md": "two words",
        },
    )

    report = check(tmp_path, CheckOptions(paths=("README.md",))).report

    assert report.checked_files == 1
    findings = [(v.path, v.severity.value) for v in report.violations]
    assert findings == ([] if severity == "off" else [("README.md", "warning")])
