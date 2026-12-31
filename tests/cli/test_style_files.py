from __future__ import annotations

import json
from pathlib import Path

import pytest

from smelt import __version__
from smelt.cli import main
from smelt.config import load_config
from smelt.config.strict_yaml import load_yaml
from smelt.diagnostics.violation import RuleDomain
from smelt.engine.redundant_settings import review_settings
from smelt.rules.registry import build_rule_set


def test_smelt_extends_the_packaged_house_style() -> None:
    root = Path(__file__).resolve().parents[2]
    assert root / "smelt/policy/style.yml" in load_config(root / "smelt.yml").inputs


def test_only_style_rules_are_shared_across_projects() -> None:
    root = Path(__file__).resolve().parents[2]
    content = load_yaml((root / "smelt/policy/style.yml").read_text(encoding="utf-8"))
    assert isinstance(content, dict)
    assert set(content) == {"version", "rules"}
    by_name = {rule.name: rule.domain for rule in build_rule_set().rules}
    assert {by_name[name] for name in content["rules"]} == {RuleDomain.STYLE}
    assert not any(name.startswith("docs/") for name in content["rules"])

    project = load_yaml((root / ".smelt/architecture.yml").read_text(encoding="utf-8"))
    assert isinstance(project, dict)
    assert set(project) == {"version", "rules", "architecture"}
    assert {by_name[name] for name in project["rules"]} == {RuleDomain.ARCHITECTURE}


def test_smelt_repeats_no_base_or_default() -> None:
    config = Path(__file__).resolve().parents[2] / "smelt.yml"
    assert review_settings(config).redundant == {config: ()}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (tmp_path / "smelt.yml").write_text(
        "version: 6\nproject: {root_packages: [app]}\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    assert main(["style", "sync"]) == 0
    return tmp_path


def test_a_copy_holds_the_packaged_settings_and_names_its_release(
    project: Path,
) -> None:
    packaged = Path(__file__).resolve().parents[2] / "smelt/policy/style.yml"
    copy = (project / ".smelt/style.yml").read_bytes().decode()
    assert copy.startswith(f"# Smelt House Style {__version__}.")
    expected = packaged.read_text(encoding="utf-8")
    assert copy.endswith(expected)
    assert main(["style", "sync", "--check"]) == 0


@pytest.mark.parametrize(
    ("policy", "status", "expected"),
    [
        pytest.param("", 0, [], id="dormant"),
        pytest.param(
            "rules: {modeling/prefer-project-base-class: {bases: {pydantic.BaseModel: app.Model}}}",
            1,
            ["modeling/prefer-project-base-class"],
            id="base-class",
        ),
        pytest.param(
            "rules: {modeling/prefer-domain-exception: {base: app.AppError}}",
            1,
            ["modeling/prefer-domain-exception"],
            id="domain-exception",
        ),
    ],
)
def test_shared_rules_are_binding_when_the_project_supplies_the_policy(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    policy: str,
    status: int,
    expected: list[str],
) -> None:
    (project / "smelt.yml").write_text(
        "version: 6\nextends: [.smelt/style.yml]\n"
        "project: {root_packages: [app]}\narchitecture: {shared: [app]}\n"
        f"{policy}\n",
        encoding="utf-8",
    )
    (project / "app").mkdir()
    (project / "app/__init__.py").write_text(
        "from pydantic import BaseModel\nclass Model(BaseModel): ...\n"
        "class AppError(Exception): ...\n",
        encoding="utf-8",
    )
    (project / "app/users.py").write_text(
        "from pydantic import BaseModel\nclass User(BaseModel):\n"
        "    def check(self) -> None:\n        raise RuntimeError('anonymous')\n",
        encoding="utf-8",
    )
    capsys.readouterr()

    assert main(["check", "--format", "json"]) == status

    report = json.loads(capsys.readouterr().out)
    assert [finding["rule"] for finding in report["violations"]] == expected
