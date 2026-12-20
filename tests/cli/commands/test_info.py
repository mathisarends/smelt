from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.cli import main
from smelt.diagnostics.violation import Category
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
    assert "fastapi" not in config
    assert "tests/missing-case-id" not in config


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


def test_family_index_is_short_and_shows_core_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["rules"]) == 0
    index = capsys.readouterr().out
    rows = index.split("\n\n")[0].splitlines()
    hidden = {
        Category.PROJECT,
        Category.DISHKA,
        Category.FASTAPI,
        Category.FASTAPI_CANON,
        Category.PYDANTIC,
    }
    assert [row.split()[0] for row in rows] == [
        family.value for family in Category if family not in hidden
    ]
    assert "smelt rules --integrations" in index
    assert "catalog defaults" in index
    assert "smelt explain FAMILY" in index
    assert "smelt rules --all" in index
    assert len(index.split()) < 150


def test_rule_listing_explains_its_columns_without_a_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--all"]) == 0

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
    assert all("fastapi" not in line and "pydantic" not in line for line in queue)
    assert "dishka/redundant-provider" in listed
    assert "fastapi-canon/contract-in-router" not in listed
    assert found["dishka/redundant-provider"]["framework_imported"] is True
    assert found["pydantic/prefer-model"]["framework_imported"] is False
    assert "framework_imported" not in found["idioms/redundant-name-alias"]


def test_canon_import_alone_does_not_recommend_plain_route_contracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "from fastapi_canon import APIRouter as Router\n",
            "smelt.yml": "version: 4\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--unconfigured", "--counts", "--format", "json"]) == 0
    found = {rule["name"]: rule for rule in json.loads(capsys.readouterr().out)}
    assert found["fastapi/missing-route-contract"]["framework_imported"] is False
    assert found["fastapi-canon/prefer-empty-response"]["framework_imported"] is True


def test_counts_require_the_unconfigured_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--counts"]) == 2
    assert "--counts requires --unconfigured" in capsys.readouterr().err


def test_integration_listing_preserves_rule_families(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["rules", "--integrations"]) == 0
    listing = capsys.readouterr().out
    assert "pytest:" in listing
    assert "tests/missing-case-id" in listing
    assert "tests/missing-skip-reason" not in listing
    assert main(["rules", "--integrations", "--format", "json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert {row["integration"] for row in catalog} == {
        "dishka",
        "pytest",
        "fastapi",
        "fastapi-canon",
        "pydantic",
    }
    case = next(row for row in catalog if row["name"] == "tests/missing-case-id")
    assert case["category"] == "tests"
    assert case["status"] == "off"
    assert case["import_roots"] == ["pytest"]
    assert main(["explain", "pytest"]) == 0
    assert "tests/missing-case-id" in capsys.readouterr().out
    assert main(["rules", "--all"]) == 0
    full = capsys.readouterr().out
    assert "fastapi-canon/contract-in-router" in full
    assert "tests/independent-case-loop" in full


def test_discovery_uses_source_and_test_imports_without_enabling_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": '"""\nfrom fastapi_canon import APIRouter\n"""\nimport pytest\n',
            "app/endpoints.py": "from fastapi import APIRouter as Router\n",
            "tests/test_endpoint.py": "import dishka\ndef test_endpoint(): ...\n",
            "smelt.yml": "version: 4\nproject: {root_packages: [app]}\nrules: {pydantic/prefer-model: hint}\n",
        },
    )
    monkeypatch.chdir(tmp_path)
    assert main(["rules"]) == 0
    default = capsys.readouterr().out
    assert "pydantic" in default
    assert "fastapi" not in default
    assert main(["rules", "--unconfigured", "--format", "json"]) == 0
    entries = {
        row["name"]: row["status"] for row in json.loads(capsys.readouterr().out)
    }
    assert entries["fastapi/missing-route-contract"] == "off"
    assert "fastapi-canon/contract-in-router" not in entries
    assert "tests/missing-case-id" not in entries
    assert "dishka/redundant-provider" not in entries
    assert "tests/missing-skip-reason" in entries
    (tmp_path / "tests/test_endpoint.py").write_text("import pytest as pt\n")
    assert main(["rules", "--unconfigured"]) == 0
    assert "tests/missing-case-id" in capsys.readouterr().out
