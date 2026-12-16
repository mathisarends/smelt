"""Rule discovery and explicit starter configuration."""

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


def test_maintainability_init_lists_individual_rules_and_optional_hints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app/__init__.py").write_text("")
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--maintainability"]) == 0
    capsys.readouterr()
    config = (tmp_path / "smelt.yml").read_text()
    assert "information-hiding: warning" not in config
    assert "visibility/prefer-private-symbol: warning" in config
    assert "visibility/prefer-private-symbol: warning" in config
    assert "visibility/prefer-private-symbol: warning" in config
    assert "# typing/duplicate-literal-type: hint" in config


def test_unconfigured_rules_skip_named_decisions_and_policy_activation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
            "style: {module_import_exemptions: []}\n"
            "rules: {visibility/prefer-private-symbol: off}\n",
        },
    )

    assert (
        main(
            [
                "rules",
                "--unconfigured",
                "--format",
                "json",
                "--config",
                str(root / "smelt.yml"),
            ]
        )
        == 0
    )
    found = {rule["name"] for rule in json.loads(capsys.readouterr().out)}
    assert "visibility/prefer-private-symbol" not in found
    assert "complexity/excess-module-imports" not in found
    assert "modeling/anonymous-tuple-record" in found


def test_rule_listing_explains_its_columns_without_a_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["rules"]) == 0

    out = capsys.readouterr().out
    assert out.splitlines()[0].split() == ["rule", "status", "severity"]
    assert "status without a smelt.yml:" in out
    assert "needs policy: declare the policy it needs first" in out


def test_rule_listing_reports_the_status_in_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
            "rules: {complexity/excess-positional-parameters: error}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--format", "json"]) == 0

    listed = {rule["name"]: rule for rule in json.loads(capsys.readouterr().out)}
    assert (
        listed["complexity/excess-positional-parameters"]["status"],
        listed["complexity/excess-positional-parameters"]["severity"],
    ) == ("on", "error")
    assert (
        listed["modeling/anonymous-tuple-record"]["status"],
        listed["modeling/anonymous-tuple-record"]["severity"],
    ) == ("off", None)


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

    lines = capsys.readouterr().out.splitlines()
    assert lines[3:7] == [
        "Enable:    rules: {architecture/forbidden-layer-dependency: error}",
        "Options:   architecture.layers.<layer>.may_depend_on, "
        "architecture.layers.<layer>.modules, architecture.import_graph.transitive, "
        "architecture.import_graph.type_checking",
        "Requires:  architecture.layers defines layer dependencies.",
        "Status:    needs policy",
    ]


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


def test_counts_order_undecided_rules_by_their_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/names.py": "class Password:\n    pass\n\n\nSecret = Password\n",
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--unconfigured", "--counts", "--format", "json"]) == 0

    found = {rule["name"]: rule for rule in json.loads(capsys.readouterr().out)}
    assert found["idioms/redundant-name-alias"]["findings"] == 1
    assert found["modeling/anonymous-tuple-record"]["findings"] == 0
    # A rule whose policy is missing cannot be enabled, so it is not counted.
    assert found["architecture/forbidden-layer-dependency"]["status"] == "needs policy"
    assert found["architecture/forbidden-layer-dependency"]["findings"] is None


def test_counts_list_the_cheapest_rules_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/names.py": "class Password:\n    pass\n\n\nSecret = Password\n",
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--unconfigured", "--counts"]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["findings", "rule", "severity"]
    counts = [int(line.split()[0]) for line in lines[1:] if line.strip()[:1].isdigit()]
    assert counts == sorted(counts)
    assert any(
        line.split()[:2] == ["1", "idioms/redundant-name-alias"] for line in lines
    )
    assert any(line.startswith("needs policy") for line in lines)


def test_counts_do_not_recommend_rules_for_libraries_the_project_does_not_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/wiring.py": "import os, dishka.integrations as di\n",
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--unconfigured", "--counts"]) == 0
    queue = capsys.readouterr().out.splitlines()
    assert main(["rules", "--unconfigured", "--counts", "--format", "json"]) == 0
    found = {rule["name"]: rule for rule in json.loads(capsys.readouterr().out)}

    listed = {line.split()[1] for line in queue if line.strip()[:1].isdigit()}
    unused = next(line for line in queue if line.startswith("not used here"))
    assert "frameworks/redundant-dishka-provider" in listed
    assert "frameworks/fastapi-canon-contract-in-router" not in listed
    assert "frameworks/fastapi-canon-contract-in-router (fastapi_canon)" in unused
    assert "frameworks/prefer-secret-type (pydantic or pydantic_settings)" in unused
    assert found["frameworks/redundant-dishka-provider"]["framework_imported"] is True
    assert found["frameworks/prefer-pydantic-model"]["framework_imported"] is False
    assert "framework_imported" not in found["idioms/redundant-name-alias"]


def test_counts_require_the_unconfigured_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--counts"]) == 2
    assert "--counts requires --unconfigured" in capsys.readouterr().err


def _mirror_project(root: Path, monkeypatch: pytest.MonkeyPatch, layout: str) -> None:
    write_project(
        root,
        {
            "app/__init__.py": "",
            "app/m.py": "def f():\n    return 1\n",
            "tests/conftest.py": "",
            "smelt.yml": "version: 3\nproject: {root_packages: [app], test_roots: [tests]}\n"
            + layout,
        },
    )
    monkeypatch.chdir(root)


def test_missing_mirror_tests_need_the_mirror_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _mirror_project(tmp_path, monkeypatch, "")

    assert main(["explain", "tests/missing-mirror-test"]) == 0
    explained = capsys.readouterr().out.splitlines()
    assert main(["rules", "--unconfigured", "--counts"]) == 0
    queue = capsys.readouterr().out

    assert "Requires:  tests.layout is mirror." in explained
    status = next(line for line in explained if line.startswith("Status:"))
    assert status.split()[1:3] == ["needs", "policy"]
    needs = next(line for line in queue.splitlines() if line.startswith("needs"))
    assert "tests/missing-mirror-test" in needs
    assert "tests/missing-mirror-test" not in queue.split("\nneeds")[0]


def test_the_mirror_layout_makes_missing_mirror_tests_the_next_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _mirror_project(tmp_path, monkeypatch, "tests: {layout: mirror}\n")

    assert main(["explain", "tests/missing-mirror-test"]) == 0
    explained = capsys.readouterr().out.splitlines()
    assert main(["rules", "--unconfigured", "--counts"]) == 0
    queue = capsys.readouterr().out

    status = next(line for line in explained if line.startswith("Status:"))
    assert status.split()[1] == "off"
    assert (
        "next step: tests.layout is mirror, so tests/missing-mirror-test can run "
        "(1 findings)." in queue
    )
