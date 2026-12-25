from __future__ import annotations

import json
import tomllib
from typing import TYPE_CHECKING

import pytest

from tests.cli.conftest import run_cli
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    write_project(
        tmp_path,
        {
            "team.yml": """\
                ruff:
                  line-length: 88
                  lint:
                    select: [F, BLE]
                    ignore: [F401]
                    per-file-ignores: {"tests/*.py": [ARG]}
                  format: {docstring-code-format: true}
                """,
            "smelt.yml": """\
                version: 5
                extends: [team.yml]
                project: {root_packages: [app]}
                ruff:
                  line-length: 100
                  lint:
                    ignore: []
                    extend-select: [T20]
                    per-file-ignores: {"cli.py": [T201]}
                """,
            "app/__init__.py": "",
        },
    )
    return tmp_path / "smelt.yml"


def test_ruff_export_is_native_toml(
    settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_cli(
        capsys, "config", "show", "--config", str(settings), "--format", "ruff"
    )
    assert (code, err) == (0, "")
    assert tomllib.loads(out) == {
        "line-length": 100,
        "lint": {
            "select": ["F", "BLE"],
            "ignore": [],
            "extend-select": ["T20"],
            "per-file-ignores": {"tests/*.py": ["ARG"], "cli.py": ["T201"]},
        },
        "format": {"docstring-code-format": True},
    }
    assert not (settings.parent / "ruff.toml").exists()


def test_ruff_settings_keep_their_origins(
    settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_cli(
        capsys,
        "config",
        "show",
        "--config",
        str(settings),
        "--format",
        "json",
        "--sources",
    )
    assert (code, err) == (0, "")
    origins = json.loads(out)["origins"]
    assert origins["ruff.lint.select"] == settings.with_name("team.yml").as_posix()
    assert origins["ruff.lint.ignore"] == settings.as_posix()


@pytest.mark.parametrize(
    ("section", "message"),
    [
        pytest.param("", "Declare ruff", id="missing"),
        pytest.param("ruff: true", "mapping of Ruff settings", id="scalar"),
        pytest.param("ruff: {lint: {ignore: [null]}}", "TOML values", id="null"),
        pytest.param("ruff: {lint: {1: true}}", "string keys", id="integer-key"),
    ],
)
def test_ruff_export_rejects_missing_or_invalid_options(
    settings: Path, capsys: pytest.CaptureFixture[str], section: str, message: str
) -> None:
    settings.write_text(
        f"version: 5\nproject: {{root_packages: [app]}}\n{section}\n", encoding="utf-8"
    )
    code, out, err = run_cli(
        capsys, "config", "show", "--config", str(settings), "--format", "ruff"
    )
    assert (code, out) == (2, "")
    assert message in err


def test_ruff_export_has_no_source_metadata(
    settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_cli(
        capsys,
        "config",
        "show",
        "--config",
        str(settings),
        "--format",
        "ruff",
        "--sources",
    )
    assert (code, out) == (2, "")
    assert "--sources with YAML or JSON" in err
