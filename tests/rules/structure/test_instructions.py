from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.engine.check import CheckOptions
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "docs/excess-instruction-words"


def _config(maximum: int) -> str:
    return (
        "version: 3\nproject: {root_packages: [app]}\n"
        f"rules: {{{RULE}: {{max: {maximum}}}}}\n"
    )


def _words(count: int) -> str:
    return " ".join(["word"] * count) + "\n"


def _findings(root: Path) -> list[tuple[str | None, str]]:
    report = check(root).report
    return [(v.path, v.message) for v in report.violations if v.code == RULE]


def test_each_instruction_file_is_measured_against_the_budget(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _config(10),
            "app/__init__.py": "",
            "AGENTS.md": _words(12),
            "app/AGENTS.md": _words(10),
            ".claude/CLAUDE.md": _words(11),
            "README.md": _words(50),
            "node_modules/pkg/AGENTS.md": _words(50),
        },
    )

    assert _findings(tmp_path) == [
        (
            ".claude/CLAUDE.md",
            ".claude/CLAUDE.md loads 11 words at session start; the budget is 10",
        ),
        ("AGENTS.md", "AGENTS.md loads 12 words at session start; the budget is 10"),
    ]


def test_imported_markdown_counts_toward_the_importing_file(tmp_path: Path) -> None:
    root = write_project(
        tmp_path / "project",
        {
            "smelt.yml": _config(8),
            "app/__init__.py": "",
            "AGENTS.md": "Keep tests fast\n",
            "CLAUDE.md": "@AGENTS.md\n@docs/agents.md\n@pyproject.toml\n"
            "@../outside.md\n`@docs/code.md`\n```\n@docs/fence.md\n```\n",
            "docs/agents.md": "Imported words @../CLAUDE.md\n",
            "docs/code.md": _words(50),
            "docs/fence.md": _words(50),
            "pyproject.toml": _words(50),
        },
    )
    (tmp_path / "outside.md").write_text(_words(50), encoding="utf-8")

    report = check(root).report
    [finding] = [v for v in report.violations if v.code == RULE]

    assert finding.path == "CLAUDE.md"
    assert finding.message == (
        "CLAUDE.md loads 14 words at session start with its imports "
        "(CLAUDE.md 8, AGENTS.md 3, docs/agents.md 3); the budget is 8"
    )
    assert finding.expected == {
        "max_instruction_words": 8,
        "words": 14,
        "files": {"CLAUDE.md": 8, "AGENTS.md": 3, "docs/agents.md": 3},
        "word_edges": [0],
    }


def test_imports_stop_after_four_levels(tmp_path: Path) -> None:
    chain = {f"docs/{level}.md": f"@{level + 1}.md\n" for level in range(1, 5)}
    write_project(
        tmp_path,
        {
            "smelt.yml": _config(5),
            "app/__init__.py": "",
            "CLAUDE.md": "@docs/1.md\n",
            **chain,
            "docs/5.md": _words(50),
        },
    )

    assert _findings(tmp_path) == []


def test_files_without_a_budget_are_not_measured(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
            "AGENTS.md": _words(5000),
        },
    )

    assert _findings(tmp_path) == []


def test_a_path_scoped_check_reports_the_named_instruction_file(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _config(2),
            "app/__init__.py": "",
            "AGENTS.md": _words(3),
            "app/AGENTS.md": _words(3),
        },
    )

    report = check(tmp_path, CheckOptions(paths=("app/AGENTS.md",))).report

    assert [(v.code, v.path) for v in report.violations] == [(RULE, "app/AGENTS.md")]
    assert report.checked_files == 1
