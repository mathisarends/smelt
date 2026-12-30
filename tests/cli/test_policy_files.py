from __future__ import annotations

import json
from pathlib import Path

import pytest

from smelt import __version__
from smelt.cli import main
from smelt.config import load_config
from smelt.engine.redundant_settings import review_settings


def test_smelt_extends_the_packaged_policy() -> None:
    root = Path(__file__).resolve().parents[2]
    assert root / "smelt/policy/base.yml" in load_config(root / "smelt.yml").inputs


def test_smelt_repeats_no_base_or_default() -> None:
    config = Path(__file__).resolve().parents[2] / "smelt.yml"
    assert review_settings(config).redundant == {config: ()}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["policy", "sync"]) == 0
    return tmp_path


def test_a_copy_holds_the_packaged_settings_and_names_its_release(
    project: Path,
) -> None:
    packaged = Path(__file__).resolve().parents[2] / "smelt/policy/base.yml"
    copy = (project / ".smelt/base.yml").read_bytes().decode()
    assert copy.startswith(f"# Smelt Policy {__version__}.")
    expected = packaged.read_text(encoding="utf-8")
    assert copy.endswith(expected)
    assert main(["policy", "check"]) == 0


@pytest.mark.parametrize(
    ("policy", "status", "expected"),
    [
        pytest.param("", 0, [], id="dormant"),
        pytest.param(
            "style: {bases: {pydantic.BaseModel: app.Model}}",
            1,
            ["modeling/prefer-project-base-class"],
            id="base-class",
        ),
        pytest.param(
            "style: {errors: {base: app.AppError}}",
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
        "version: 5\nextends: [.smelt/base.yml]\n"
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
