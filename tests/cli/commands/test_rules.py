from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.cli import main
from smelt.diagnostics.violation import Category
from tests.helpers import add_packs, write_project

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_domain_catalogs_partition_the_family_and_preserve_rule_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["rules", "--format", "json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert main(["style", "rules", "--format", "json"]) == 0
    style = json.loads(capsys.readouterr().out)
    assert main(["architecture", "rules", "--format", "json"]) == 0
    architecture = json.loads(capsys.readouterr().out)
    assert style == [item for item in catalog if item["domain"] == "style"]
    assert architecture == [
        item for item in catalog if item["domain"] == "architecture"
    ]
    assert len(style) + len(architecture) == len(catalog)
    assert "api/prefer-facade-import" in {item["name"] for item in style}
    assert {
        "api/forbidden-module-import",
        "complexity/excess-module-imports",
        "layout/workspace-layout-convention",
    } <= {item["name"] for item in architecture}
    assert main(["architecture", "explain", "api", "--format", "json"]) == 0
    family = json.loads(capsys.readouterr().out)["rules"]
    assert {item["name"] for item in family} == {
        item["name"] for item in architecture if item["category"] == "api"
    }


def test_unconfigured_rules_skip_named_decisions_and_policy_activation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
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
        Category.PYDANTIC,
    }
    assert [row.split()[0] for row in rows] == [
        family.value for family in Category if family not in hidden
    ]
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
    assert out.splitlines()[0].split() == ["rule", "status"]
    assert "status without a smelt.yml:" in out
    assert "needs policy: declare the policy it needs first" in out


def test_rule_listing_reports_the_status_in_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n"
            "rules: {complexity/excess-positional-parameters: on}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--format", "json"]) == 0

    listed = {rule["name"]: rule for rule in json.loads(capsys.readouterr().out)}
    assert listed["complexity/excess-positional-parameters"]["status"] == "on"
    assert listed["modeling/anonymous-tuple-record"]["status"] == "off"
    assert all(
        "severity" not in row and "default_severity" not in row
        for row in listed.values()
    )


def test_counts_order_undecided_rules_by_their_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/names.py": "class Password:\n    pass\n\n\nSecret = Password\n",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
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
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--unconfigured", "--counts"]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["findings", "rule"]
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
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
        },
    )
    add_packs(tmp_path, "dishka")
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--unconfigured", "--counts"]) == 0
    queue = capsys.readouterr().out.splitlines()
    assert main(["rules", "--unconfigured", "--counts", "--format", "json"]) == 0
    found = {rule["name"]: rule for rule in json.loads(capsys.readouterr().out)}

    listed = {line.split()[1] for line in queue if line.strip()[:1].isdigit()}
    assert all("pydantic" not in line for line in queue)
    assert "dishka/redundant-provider" in listed
    assert "pydantic/prefer-model" not in listed
    assert found["dishka/redundant-provider"]["framework_imported"] is True
    assert found["pydantic/prefer-model"]["framework_imported"] is False
    assert "framework_imported" not in found["idioms/redundant-name-alias"]


def test_similar_import_prefix_does_not_recommend_a_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "from dishka_helpers import Provider\n",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
        },
    )
    add_packs(tmp_path, "dishka")
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--unconfigured", "--counts", "--format", "json"]) == 0
    found = {rule["name"]: rule for rule in json.loads(capsys.readouterr().out)}
    assert found["dishka/redundant-provider"]["framework_imported"] is False


def test_counts_require_the_unconfigured_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    assert main(["rules", "--counts"]) == 2
    assert "--counts requires --unconfigured" in capsys.readouterr().err


def test_integration_listing_preserves_rule_families(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
        },
    )
    add_packs(tmp_path, "dishka")
    monkeypatch.chdir(tmp_path)
    assert main(["rules", "--all"]) == 0
    listing = capsys.readouterr().out
    assert "dishka/redundant-provider" in listing
    assert "tests/independent-case-loop" in listing
    assert "[pytest]" in listing
    assert "tests/missing-case-id" in listing
    assert "tests/missing-skip-reason" in listing
    assert main(["rules", "--all", "--format", "json"]) == 0
    catalog = json.loads(capsys.readouterr().out)
    assert {row["integration"] for row in catalog if row.get("integration")} == {
        "dishka",
        "pytest",
        "pydantic",
    }
    case = next(row for row in catalog if row["name"] == "tests/missing-case-id")
    assert case["category"] == "tests"
    assert case["status"] == "off"
    assert case["import_roots"] == ["pytest"]
    assert main(["explain", "pytest"]) == 0
    assert "tests/missing-case-id" in capsys.readouterr().out


def test_discovery_uses_source_and_test_imports_without_enabling_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": '"""\nfrom pydantic import BaseModel\n"""\nimport pytest\n',
            "app/endpoints.py": "from dishka import Provider as Base\n",
            "tests/test_endpoint.py": "import pydantic\ndef test_endpoint(): ...\n",
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {idioms/redundant-name-alias: on}\n",
        },
    )
    add_packs(tmp_path, "dishka")
    monkeypatch.chdir(tmp_path)
    assert main(["rules"]) == 0
    default = capsys.readouterr().out
    assert "idioms" in default
    assert "dishka" not in default
    assert main(["rules", "--unconfigured", "--format", "json"]) == 0
    entries = {
        row["name"]: row["status"] for row in json.loads(capsys.readouterr().out)
    }
    assert entries["dishka/redundant-provider"] == "off"
    assert "tests/missing-case-id" not in entries
    assert "pydantic/prefer-model" not in entries
    assert "tests/missing-skip-reason" in entries
    (tmp_path / "tests/test_endpoint.py").write_text("import pytest as pt\n")
    assert main(["rules", "--unconfigured"]) == 0
    assert "tests/missing-case-id" in capsys.readouterr().out
