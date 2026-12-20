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


def test_missing_budget_only_checks_selected_markdown(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + """\
  markdown: ["docs/**/*.md"]
rules:
  docs/missing-document-budget: warning
ignore:
  - rule: docs/missing-document-budget
    paths: [docs/legacy/**]
    reason: Archived release notes are kept verbatim.
""",
            "app/__init__.py": "",
            "README.md": "one",
            "notes.md": "unlimited",
            "docs/guide.md": "covered",
            "docs/legacy/archive.md": "unlimited",
            "docs/nested/new.md": "new",
            "docs/nested/new.txt": "not markdown",
        },
    )
    report = check(tmp_path).report
    assert [(v.code, v.path, v.severity.value) for v in report.violations] == [
        ("docs/missing-document-budget", "docs/nested/new.md", "warning"),
    ]


def test_select_missing_budget_without_budgets(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 4\nproject: {root_packages: [app], exclude: {vendor/**: External}}\n",
            "app/__init__.py": "",
            "README.md": "uncovered",
            "docs/first.md": "uncovered",
            "vendor/README.md": "external",
        },
    )
    assert not check(tmp_path).report.violations
    report = check(
        tmp_path, CheckOptions(select=("docs/missing-document-budget",))
    ).report
    assert [v.path for v in report.violations] == ["README.md", "docs/first.md"]


def test_only_local_unmatched_budget_globs_warn(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": 'version: 4\ndocs: {budgets: {"shared/*.md": 50}}\n',
            "smelt.yml": """\
version: 4
extends: [base.yml]
project: {root_packages: [app]}
docs:
  budgets:
    "docs/*.md": 200
    "docs/a.md": 10
    "./old/*.md": 100
""",
            "app/__init__.py": "",
            "docs/a.md": "one",
        },
    )
    report = check(tmp_path).report
    [warning] = report.configuration_diagnostics
    assert warning.key == "docs.budgets../old/*.md"
    assert "matches no file" in warning.message


def test_paragraphs_count_wrapped_prose_once(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 4
project: {root_packages: [app]}
rules: {docs/excess-paragraph-words: {max: 3}}
""",
            "app/__init__.py": "",
            "guide.md": """\
---
title: A very long title
---
# A very long heading

One **two**
[three](https://example.org) four.

- one two three
  - one two three four

    ```python
    one two three four
    ```

> One two
> three four five

| A very long heading |
| --- |
| one two three four |

<div>one two three four</div>

One `two three`.
""",
        },
    )
    found = check(tmp_path).report.violations
    assert [(v.line, v.expected["words"]) for v in found if v.expected] == [
        (6, 4),
        (10, 4),
        (16, 5),
    ]
    assert {v.code for v in found} == {"docs/excess-paragraph-words"}
    assert {v.severity.value for v in found} == {"hint"}


def test_markdown_scope_preserves_independent_budgets(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 4
project: {root_packages: [app]}
docs:
  markdown: ["guides/**/*.md"]
  budgets: {README.md: 1, "guides/*.md": 100}
rules:
  docs/excess-paragraph-words: {max: 2}
  docs/missing-document-budget: error
""",
            "app/__init__.py": "",
            "README.md": "three words here",
            "guides/details.md": "three words here",
            "guides/part/a.md": "two words",
            "guides/part/a.txt": "three words here",
        },
    )
    found = check(tmp_path).report.violations
    assert [(v.path, v.code) for v in found] == [
        ("README.md", "docs/excess-document-words"),
        ("guides/details.md", "docs/excess-paragraph-words"),
        ("guides/part/a.md", "docs/missing-document-budget"),
    ]
