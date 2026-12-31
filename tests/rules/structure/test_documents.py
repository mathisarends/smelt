from __future__ import annotations

from importlib.resources import files
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "docs/excess-document-words"
CONFIG = """\
version: 5
project:
  root_packages: [app]
  exclude:
    "vendor/**": External documentation.
docs:
  prose_budgets:
    README.md: 2
    "**/SKILL.md": 3
    "docs/*.md": 5
    docs/details.md: 1
"""


@pytest.mark.parametrize(
    ("budgets", "rule"),
    [
        ("{}", "docs/missing-document-budget"),
        ('{"**/SKILL.md": 1}', RULE),
    ],
)
def test_only_the_unmodified_installed_skill_is_exempt(
    tmp_path: Path, budgets: str, rule: str
) -> None:
    path = ".agents/skills/smelt/SKILL.md"
    skill = (
        files("smelt")
        .joinpath("skills", "smelt", "SKILL.md")
        .read_text(encoding="utf-8")
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                f'docs: {{markdown: ["**/*.md"], prose_budgets: {budgets}}}\n'
                "rules: {docs/missing-document-budget: on}\n"
            ),
            "app/__init__.py": "",
            path: skill,
            ".agents/skills/smelt/VERSION": "0.36.0\n",
        },
    )
    assert not check(tmp_path).report.failed
    (tmp_path / path).write_text(skill + "\nLocal edits.\n", encoding="utf-8")
    [finding] = check(tmp_path).report.violations
    assert (finding.code, finding.path) == (rule, path)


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


@pytest.mark.parametrize("state", ["on", "off"])
def test_scoped_document_check_respects_state(tmp_path: Path, state: str) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG + f"rules:\n  {RULE}: {state}\n",
            "app/__init__.py": "",
            "README.md": "a short readme",
            "docs/details.md": "two words",
        },
    )

    report = check(tmp_path, CheckOptions(paths=("README.md",))).report

    assert report.checked_files == 1
    findings = [v.path for v in report.violations]
    assert findings == ([] if state == "off" else ["README.md"])


def test_a_markdown_budget_counts_prose_and_table_cells_but_no_code(
    tmp_path: Path,
) -> None:
    text = "one two\n\n```sh\nthree four\n```\n\n    five six\n\n| a | b |\n| - | - |\n| c | d |\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
docs: {prose_budgets: {README.md: 6, AGENTS.md: 1, notes.txt: 2}}
""",
            "app/__init__.py": "",
            "README.md": text,
            "AGENTS.md": text,
            "notes.txt": text,
        },
    )

    violations = check(tmp_path).report.violations

    assert [(v.path, v.message) for v in violations] == [
        (
            "AGENTS.md",
            "AGENTS.md has 6 words outside code blocks, exceeding the 1-word budget for AGENTS.md",
        ),
        (
            "notes.txt",
            "notes.txt has 23 words, exceeding the 2-word budget for notes.txt",
        ),
    ]


ALLOWLIST = """\
version: 5
project:
  root_packages: [app]
  exclude:
    "vendor/**": External documentation.
docs:
  allow: [README.md, "docs/adr/*.md"]
  markdown: [README.md]
"""


def test_only_listed_markdown_files_are_permitted(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": ALLOWLIST,
            "app/__init__.py": "",
            "app/README.md": "not the root readme",
            "README.md": "permitted",
            "IMPLEMENTATION_SUMMARY.md": "",
            "docs/adr/0001-use-postgres.md": "permitted",
            "docs/adr/drafts/0002-use-redis.md": "nested",
            "docs/notes.txt": "not markdown",
            "vendor/GUIDE.md": "outside the project scope",
            "node_modules/demo/README.md": "outside the project scope",
        },
    )

    violations = check(tmp_path).report.violations

    assert [(v.code, v.path) for v in violations] == [
        ("docs/forbidden-document", "IMPLEMENTATION_SUMMARY.md"),
        ("docs/forbidden-document", "app/README.md"),
        ("docs/forbidden-document", "docs/adr/drafts/0002-use-redis.md"),
    ]
    assert violations[0].hint is not None
    assert "docs.allow" in violations[0].hint
    assert "runtime" in violations[0].hint


def test_member_pattern_alone_permits_nothing_outside_a_workspace(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
docs: {allow: ["{member}/README.md"]}
""",
            "app/__init__.py": "",
            "README.md": "",
            "app/README.md": "",
        },
    )

    assert [v.path for v in check(tmp_path).report.violations] == [
        "README.md",
        "app/README.md",
    ]


def test_house_style_leaves_markdown_files_and_word_limits_to_the_project(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/style.yml": files("smelt")
            .joinpath("policy/style.yml")
            .read_text(encoding="utf-8"),
            "smelt.yml": """\
version: 6
extends: [.smelt/style.yml]
project: {root_packages: [app]}
""",
            "app/__init__.py": "",
            "docs/draft.md": "Unpublished.",
            "README.md": "word " * 401,
            "AGENTS.md": "word " * 251,
            "app/CLAUDE.md": "word " * 251,
        },
    )

    outcome = check(tmp_path)
    assert not any(rule.name.startswith("docs/") for rule in outcome.active)
    assert outcome.report.violations == ()


def test_project_budgets_limit_readmes_and_agent_files_at_every_depth(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/docs.yml": """\
version: 6
docs:
  allow: [README.md, "{member}/README.md", "**/AGENTS.md", "**/CLAUDE.md"]
  prose_budgets: {"**/README.md": 400, "**/AGENTS.md": 150, "**/CLAUDE.md": 150}
""",
            "smelt.yml": """\
version: 6
extends: [.smelt/docs.yml]
project: {workspace: uv}
docs: {allow: {extend: [frontend/README.md]}}
""",
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]\nexclude = ["libs/old"]',
            "libs/core/pyproject.toml": '[project]\nname = "core"',
            "libs/core/src/core/__init__.py": "",
            "README.md": "word " * 400,
            "libs/core/README.md": "word " * 401,
            "libs/core/src/core/README.md": "",
            "libs/core/AGENTS.md": "word " * 151,
            "libs/core/src/CLAUDE.md": "word " * 151,
            "libs/old/README.md": "",
            "frontend/README.md": "",
            "docs/README.md": "",
        },
    )

    report = check(
        tmp_path, CheckOptions(select=("docs/forbidden-document", RULE))
    ).report

    assert [(v.path, v.code) for v in report.violations] == [
        ("docs/README.md", "docs/forbidden-document"),
        ("libs/core/AGENTS.md", RULE),
        ("libs/core/README.md", RULE),
        ("libs/core/src/CLAUDE.md", RULE),
        ("libs/core/src/core/README.md", "docs/forbidden-document"),
        ("libs/old/README.md", "docs/forbidden-document"),
    ]


def test_a_project_list_replaces_the_inherited_one(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "docs: {allow: [README.md, GUIDE.md]}\n",
            "smelt.yml": """\
version: 5
extends: [base.yml]
project: {root_packages: [app]}
docs: {allow: [README.md]}
""",
            "app/__init__.py": "",
            "README.md": "permitted",
            "GUIDE.md": "permitted only by the base",
        },
    )

    assert [v.path for v in check(tmp_path).report.violations] == ["GUIDE.md"]


def test_a_project_adds_its_pages_to_the_inherited_list(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "docs: {allow: [README.md]}\n",
            "smelt.yml": """\
version: 5
extends: [base.yml]
project: {root_packages: [app]}
docs: {allow: {extend: ["docs/*.md"]}}
""",
            "app/__init__.py": "",
            "README.md": "permitted by the base",
            "docs/guide.md": "permitted by the project",
            "PLAN.md": "permitted by neither",
        },
    )

    assert [v.path for v in check(tmp_path).report.violations] == ["PLAN.md"]


def test_an_entry_for_one_page_cannot_raise_the_budget_of_its_folder(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
docs: {prose_budgets: {"docs/**/*.md": 2, docs/guide.md: 50}}
""",
            "app/__init__.py": "",
            "docs/guide.md": "one two three",
        },
    )

    [violation] = check(tmp_path).report.violations

    assert violation.message == (
        "docs/guide.md has 3 words outside code blocks, "
        "exceeding the 2-word budget for docs/**/*.md"
    )


def test_missing_budget_only_checks_selected_markdown(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + """\
  markdown: ["docs/**/*.md"]
rules:
  docs/missing-document-budget: on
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
    assert [(v.code, v.path) for v in report.violations] == [
        ("docs/missing-document-budget", "docs/nested/new.md"),
    ]


def test_select_missing_budget_without_budgets(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app], exclude: {vendor/**: External}}\n",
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
            "base.yml": 'version: 5\ndocs: {prose_budgets: {"shared/*.md": 50}}\n',
            "smelt.yml": """\
version: 5
extends: [base.yml]
project: {root_packages: [app]}
docs:
  prose_budgets:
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
    assert warning.key == "docs.prose_budgets../old/*.md"
    assert "matches no file" in warning.message


def test_markdown_scope_preserves_independent_budgets(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
version: 5
project: {root_packages: [app]}
docs:
  markdown: ["guides/**/*.md"]
  prose_budgets: {README.md: 1, "guides/*.md": 100}
rules:
  docs/missing-document-budget: on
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
        ("guides/part/a.md", "docs/missing-document-budget"),
    ]
