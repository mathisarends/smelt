from __future__ import annotations

import os
import sysconfig
from typing import TYPE_CHECKING

import pytest

from smelt.analysis.errors import AnalysisError
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from pathlib import Path

PROJECT = {
    "smelt.yml": """
        version: 5
        project:
          root_packages: [shop]
        style:
          forbidden_names: [utils]
        rules:
          layout/module-name-convention: on
    """,
    "shop/__init__.py": "",
    "shop/orders.py": "ORDERS = 1\n",
}


def test_profiled_check_reports_core_phases_to_stderr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_project(tmp_path, PROJECT)
    monkeypatch.setenv("SMELT_PROFILE", "1")

    check(tmp_path)

    phases = capsys.readouterr().err.splitlines()
    assert any(line.endswith(" discover files") for line in phases)
    assert any(line.endswith(" rule layout/module-name-convention") for line in phases)
    assert phases[-1].startswith("smelt profile: --internal-check took ")


def test_unprofiled_check_keeps_stderr_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(tmp_path, PROJECT)

    check(tmp_path)

    assert capsys.readouterr().err == ""


def test_check_rejects_a_launcher_from_another_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(tmp_path, PROJECT)
    other = tmp_path / "other"
    metadata = other / "smelt_cli-1.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: smelt-cli\nVersion: 1.0\n")
    filename = "Scripts/smelt.exe" if os.name == "nt" else "bin/smelt"
    (metadata / "RECORD").write_text(f"{filename},,\n")
    launcher = other / filename
    launcher.parent.mkdir()
    launcher.touch()
    monkeypatch.syspath_prepend(str(other))
    monkeypatch.delenv("SMELT_NATIVE_CLIENT", raising=False)
    monkeypatch.setattr(sysconfig, "get_path", lambda name: str(tmp_path))

    with pytest.raises(AnalysisError, match="need the native smelt launcher"):
        check(tmp_path)
