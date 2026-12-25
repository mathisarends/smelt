from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


def test_suppression_review_distinguishes_inline_and_full_audits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["explain", "meta/unused-suppression"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "Findings:  smelt check" in lines
    assert "Inline:    smelt check --select meta/unused-suppression" in lines


def test_removed_information_hiding_selector_has_a_migration_hint(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["explain", "information-hiding"]) == 2
    assert 'renamed to "visibility/prefer-private-symbol"' in capsys.readouterr().err


def test_explain_uses_the_project_enum_convention(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nstyle: {str_enum_values: auto}\n",
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", "modeling/str-enum-value-convention"]) == 0
    assert 'Project:   style.str_enum_values "auto"' in capsys.readouterr().out


@pytest.mark.parametrize(
    ("rule", "minimum", "required"),
    [
        ("typing/prefer-type-statement", "3.11", "3.12"),
        ("typing/prefer-inline-type-parameters", "3.11", "3.12"),
        ("modeling/prefer-str-enum-alias", "3.10", "3.11"),
        ("modeling/prefer-str-enum-discriminator", "3.10", "3.11"),
        ("modeling/prefer-str-enum-dispatch", "3.10", "3.11"),
        ("idioms/prefer-match-type-dispatch", "3.9", "3.10"),
        ("typing/forbidden-future-annotations", "3.13", "3.14"),
        ("pydantic/prefer-copy-replace", "3.12", "3.13"),
    ],
)
def test_explain_distinguishes_enabled_and_applicable_rules(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    rule: str,
    minimum: str,
    required: str,
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "pyproject.toml": f'[project]\nrequires-python = ">={minimum}"\n',
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "style: {future_annotations: when-needed, type_dispatch: {style: match}}\n"
                f"rules: {{{rule}: on}}\n"
            ),
        },
    )
    assert main(["explain", rule, "--config", str(tmp_path / "smelt.yml")]) == 0
    out = capsys.readouterr().out
    assert "Status:    on" in out
    assert (
        f"quiet in pyproject.toml: needs Python {required}+, minimum is {minimum}"
        in out
    )


def test_explain_reports_only_incompatible_workspace_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rule = "pydantic/prefer-copy-replace"
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 5\nproject: {{workspace: uv}}\nrules: {{{rule}: on}}\n",
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]\n',
            "libs/old/src/old/__init__.py": "",
            "libs/old/pyproject.toml": '[project]\nrequires-python = ">=3.12"\n',
            "libs/new/src/new/__init__.py": "",
            "libs/new/pyproject.toml": (
                '[project]\nrequires-python = ">=3.13"\ndependencies = ["pydantic>=2.10"]\n'
            ),
            "libs/client/src/client/__init__.py": "",
            "libs/client/pyproject.toml": (
                '[project]\nrequires-python = ">=3.13"\ndependencies = ["pydantic==2.9"]\n'
            ),
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", rule, "--format", "json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == {"status": "on"}
    assert result["version_notes"] == [
        "fix in libs/client/pyproject.toml: needs Pydantic 2.10+, declared pydantic==2.9",
        "quiet in libs/old/pyproject.toml: needs Python 3.13+, minimum is 3.12",
    ]


def test_explain_tells_an_unknown_python_floor_from_a_supported_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\n"
                "rules: {typing/prefer-type-statement: on, modeling/prefer-str-enum-alias: on}\n"
            ),
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", "typing/prefer-type-statement"]) == 0
    assert "needs Python 3.12+, minimum is unknown" in capsys.readouterr().out
    assert main(["explain", "modeling/prefer-str-enum-alias"]) == 0
    assert "quiet" not in capsys.readouterr().out
    assert main(["explain", "typing/prefer-inline-type-parameters"]) == 0
    assert "quiet" not in capsys.readouterr().out


def test_explain_respects_package_scope_and_explicit_annotation_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/vendor/__init__.py": "",
            "app/vendor/pyproject.toml": '[project]\nrequires-python = ">=3.9"\n',
            "pyproject.toml": '[project]\nrequires-python = ">=3.12"\n',
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                style: {future_annotations: forbid}
                rules: {typing/prefer-type-statement: on}
                overrides:
                  - match: app.vendor
                    rules:
                      typing/prefer-type-statement: {state: off, reason: External types.}
                """,
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", "typing/prefer-type-statement"]) == 0
    aliases = capsys.readouterr().out
    assert "Status:    on" in aliases
    assert "Version:" not in aliases
    assert main(["explain", "typing/forbidden-future-annotations"]) == 0
    annotations = capsys.readouterr().out
    assert "Status:    on" in annotations
    assert "Version:" not in annotations


def test_explain_honors_the_policy_target_and_a_missing_dependency_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "pyproject.toml": '[project]\nrequires-python = ">=3.11"\n',
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app], python_version: '3.14'}\n"
                "style: {future_annotations: when-needed}\n"
                "rules: {typing/prefer-type-statement: on, pydantic/prefer-copy-replace: on}\n"
            ),
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", "typing/prefer-type-statement"]) == 0
    assert "Version:" not in capsys.readouterr().out
    assert main(["explain", "typing/redundant-future-annotations"]) == 0
    assert "handled by typing/forbidden-future-annotations" in capsys.readouterr().out
    assert main(["explain", "pydantic/prefer-copy-replace"]) == 0
    assert "needs Pydantic 2.10+, minimum is unknown" in capsys.readouterr().out


def test_explain_shows_the_inherited_project_limit_before_catalog_examples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rule = "complexity/excess-positional-parameters"
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "base.yml": f"rules:\n  {rule}: {{state: on, max: 0}}\n",
            "smelt.yml": "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", rule]) == 0
    out = capsys.readouterr().out
    assert "Status:    on in base.yml" in out
    assert "Project:   max 0" in out
    assert "Enable:" not in out
    assert "Why:" not in out
    assert "default 5" not in out
    assert len(out.split()) < 110
    assert main(["explain", rule, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["project_options"] == {"max": 0}
    assert main(["explain", rule, "--verbose"]) == 0
    details = capsys.readouterr().out
    assert "Why:" in details
    assert "Good:" in details
    assert "How to fix:" in details


def test_explain_shows_how_to_enable_and_the_project_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["explain", "architecture/forbidden-layer-dependency"]) == 0

    out = capsys.readouterr().out
    assert "Status:    needs policy" in out
    assert "Requires:  architecture.layers defines layer dependencies." in out
    assert "Enable:" not in out
    assert "Findings:" not in out
    assert "Options:" not in out
    assert (
        main(["explain", "architecture/forbidden-layer-dependency", "--verbose"]) == 0
    )
    assert (
        "Options:   architecture.layers.<layer>.may_depend_on"
        in capsys.readouterr().out
    )


def test_explain_names_the_file_that_decides_the_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "base.yml": "rules: {modeling/prefer-error-name: on, "
            "modeling/prefer-domain-exception: on}\n",
            "local.yml": "rules: {complexity/excess-comprehension-steps: on}\n",
            "smelt.yml": (
                "version: 5\n"
                "extends: [base.yml, local.yml]\n"
                "project: {root_packages: [app]}\n"
                "rules: {tests/missing-skip-reason: on}\n"
            ),
        },
    )
    monkeypatch.chdir(project)
    statuses = {}
    for rule in (
        "modeling/prefer-error-name",
        "modeling/prefer-domain-exception",
        "complexity/excess-comprehension-steps",
        "tests/missing-skip-reason",
        "meta/unused-suppression",
        "complexity/excess-positional-parameters",
    ):
        assert main(["explain", rule]) == 0
        out = capsys.readouterr().out
        statuses[rule] = next(line for line in out.splitlines() if "Status:" in line)

    assert statuses == {
        "modeling/prefer-error-name": "Status:    on in base.yml",
        "modeling/prefer-domain-exception": "Status:    needs policy in base.yml",
        "complexity/excess-comprehension-steps": "Status:    on in local.yml",
        "tests/missing-skip-reason": "Status:    on in smelt.yml",
        "meta/unused-suppression": "Status:    on by default",
        "complexity/excess-positional-parameters": "Status:    off",
    }


def test_explain_json_omits_the_status_outside_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert (
        main(["explain", "complexity/excess-positional-parameters", "--format", "json"])
        == 0
    )

    data = json.loads(capsys.readouterr().out)
    assert data["status"] is None
    assert data["options"] == ["max (default 5)", "overrides"]
    assert data["requires_policy"] is None


def test_explain_states_when_a_finding_is_a_smell_and_how_to_list_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["explain", "modeling/prefer-error-name"]) == 0

    lines = capsys.readouterr().out.splitlines()
    brief = [line for line in lines if line.startswith(("Smell:", "No smell:", "Fix:"))]
    assert [line.split(":")[0] for line in brief] == ["Smell", "No smell", "Fix"]
    assert "Findings:  smelt check --select modeling/prefer-error-name" in lines
    assert main(["explain", "modeling/prefer-error-name", "--format", "json"]) == 0
    explained = json.loads(capsys.readouterr().out)
    assert explained["no_smell"].startswith("A published name")
    assert explained["repair"].startswith("Rename to the suggested name")
