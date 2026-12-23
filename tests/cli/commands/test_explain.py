from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.cli import main
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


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
            "smelt.yml": "version: 4\nproject: {root_packages: [app]}\nstyle: {str_enum_values: auto}\n",
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", "modeling/str-enum-value-convention"]) == 0
    assert 'Project:   style.str_enum_values "auto"' in capsys.readouterr().out


def test_explain_shows_the_inherited_project_limit_before_catalog_examples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rule = "complexity/excess-positional-parameters"
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "base.yml": f"rules:\n  {rule}: {{severity: error, max: 0}}\n",
            "smelt.yml": "version: 4\nextends: base.yml\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["explain", rule]) == 0
    out = capsys.readouterr().out
    assert "Status:    on (error) in base.yml" in out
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
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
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
    site = write_project(
        tmp_path / "site",
        {"house_policy/base.yml": "rules: {modeling/prefer-error-name: error}\n"},
    )
    monkeypatch.syspath_prepend(str(site))
    project = write_project(
        tmp_path / "project",
        {
            "app/__init__.py": "",
            "local.yml": "rules: {complexity/excess-comprehension-steps: warning}\n",
            "smelt.yml": (
                "version: 3\n"
                "extends: [pkg:house_policy/base.yml, local.yml]\n"
                "project: {root_packages: [app]}\n"
                "rules: {tests/missing-skip-reason: error}\n"
            ),
        },
    )
    monkeypatch.chdir(project)
    statuses = {}
    for rule in (
        "modeling/prefer-error-name",
        "complexity/excess-comprehension-steps",
        "tests/missing-skip-reason",
        "meta/unused-suppression",
        "complexity/excess-positional-parameters",
    ):
        assert main(["explain", rule]) == 0
        out = capsys.readouterr().out
        statuses[rule] = next(line for line in out.splitlines() if "Status:" in line)

    assert statuses == {
        "modeling/prefer-error-name": "Status:    on (error) in pkg:house_policy/base.yml",
        "complexity/excess-comprehension-steps": "Status:    on (warning) in local.yml",
        "tests/missing-skip-reason": "Status:    on (error) in smelt.yml",
        "meta/unused-suppression": "Status:    on (warning) by default",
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
