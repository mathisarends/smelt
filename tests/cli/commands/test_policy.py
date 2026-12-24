from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt import __version__
from smelt.cli import main
from tests.cli.conftest import run_cli
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return write_project(
        tmp_path,
        {
            "pyproject.toml": """\
                [project]
                name = "example"

                [tool.ruff]
                extend = "ruff.base.toml"
                line-length = 100
                """,
            "smelt.yml": """\
                version: 4
                extends: [smelt.base.yml]
                project: {root_packages: [app]}
                style: {imports: absolute}
                """,
            "app/__init__.py": "",
        },
    )


def test_sync_and_check_only_manage_the_copies(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configs = {path: path.read_bytes() for path in project.iterdir() if path.is_file()}
    code, out, _ = run_cli(capsys, "policy", "check")
    assert code == 1
    assert "smelt.base.yml  missing" in out
    assert "ruff.base.toml  missing" in out
    assert "smelt policy sync" in out
    assert not (project / "smelt.base.yml").exists()

    assert main(["policy", "sync"]) == 0
    for path, original in configs.items():
        assert path.read_bytes() == original
    smelt = project / "smelt.base.yml"
    ruff = project / "ruff.base.toml"
    assert f"# Smelt Policy {__version__}" in smelt.read_text(encoding="utf-8")
    assert "typing/prefer-type-statement: error" in smelt.read_text(encoding="utf-8")
    assert 'required-version = ">=0.16.0"' in ruff.read_text(encoding="utf-8")
    smelt.write_text(
        smelt.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n"
    )
    before = smelt.stat().st_mtime_ns
    assert main(["policy", "check"]) == 0
    assert main(["policy", "sync"]) == 0
    assert smelt.stat().st_mtime_ns == before
    assert b"\r\n" in smelt.read_bytes()


def test_sync_works_while_the_project_still_extends_a_package_base(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project / "smelt.yml"
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace("smelt.base.yml", "pkg:house_policy/base.yml"), encoding="utf-8"
    )

    code, _, err = run_cli(capsys, "check")
    assert code == 2
    assert "run `smelt policy sync` and set extends: [smelt.base.yml]" in err

    assert main(["policy", "sync"]) == 0
    config.write_text(text, encoding="utf-8")
    capsys.readouterr()
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert "extends smelt.base.yml" in out


def test_show_lists_sources_and_only_project_settings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "show")

    assert code == 0, err
    assert f"Smelt Policy {__version__}" in out
    assert "extends smelt.base.yml" in out
    assert "extends ruff.base.toml" in out
    assert 'style.imports = "absolute"' in out
    assert "line-length = 100" in out
    assert "typing/prefer-type-statement" not in out
    assert "example" not in out


def test_old_version_and_edits_are_reported_without_repairing_them(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    smelt = project / "smelt.base.yml"
    ruff = project / "ruff.base.toml"
    original = smelt.read_text(encoding="utf-8")
    old = original.replace(__version__, "0.1.0", 1)
    smelt.write_text(old, encoding="utf-8")
    ruff.write_bytes(ruff.read_bytes() + b"# local\n")

    code, out, _ = run_cli(capsys, "policy", "check")

    assert code == 1
    assert "out of date (0.1.0)" in out
    assert "ruff.base.toml  modified" in out
    assert smelt.read_text(encoding="utf-8") == old
    assert ruff.read_bytes().endswith(b"# local\n")
    assert main(["policy", "sync"]) == 0
    assert smelt.read_text(encoding="utf-8") == original
    assert main(["policy", "check"]) == 0


def test_sync_preserves_an_existing_unmanaged_file_until_explicitly_replaced(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    local = project / "ruff.base.toml"
    local.write_bytes(b"line-length = 98\n")

    code, _, err = run_cli(capsys, "policy", "sync")

    assert code == 2
    assert "--force" in err
    assert local.read_bytes() == b"line-length = 98\n"
    assert not (project / "smelt.base.yml").exists()
    assert main(["policy", "sync", "--force"]) == 0
    assert main(["policy", "check"]) == 0


def test_explicit_config_syncs_beside_the_config_from_another_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project / "app")
    assert main(["policy", "sync", "--config", "../smelt.yml"]) == 0
    assert main(["--config", "../smelt.yml", "policy", "check"]) == 0
    assert (project / "ruff.base.toml").is_file()
    assert not (project / "app/ruff.base.toml").exists()


def test_workspace_member_uses_the_root_copies(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        project,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["members/*"]\n',
            "smelt.yml": "version: 4\nproject: {workspace: uv}\n",
            "members/app/pyproject.toml": '[project]\nname = "app"\n',
        },
    )
    monkeypatch.chdir(project / "members/app")
    assert main(["policy", "sync"]) == 0
    assert main(["policy", "check"]) == 0
    assert (project / "smelt.base.yml").is_file()
    assert not (project / "members/app/smelt.base.yml").exists()


def test_sync_requires_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["policy", "sync"]) == 2
    assert not (tmp_path / "smelt.base.yml").exists()
