from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING

import pytest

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
            "pyproject.toml": '[project]\nname = "app"\n',
            "team.yml": "ruff: {lint: {select: [T20]}, format: {quote-style: single}}\n",
            "smelt.yml": """\
                version: 5
                extends: [team.yml]
                project: {root_packages: [app]}
                ruff: {line-length: 100}
                """,
            "app/__init__.py": "",
        },
    )


def test_sync_and_verify_use_the_same_editor_file(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = project / "ruff.toml"
    assert main(["policy", "check"]) == 1
    assert main(["verify"]) == 1
    assert not path.exists()
    assert main(["policy", "sync"]) == 0
    assert not (project / ".smelt").exists()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["line-length"] == 100
    assert data["lint"]["select"] == ["T20"]
    modified = path.stat().st_mtime_ns
    assert main(["policy", "sync"]) == 0
    assert path.stat().st_mtime_ns == modified
    assert main(["policy", "check"]) == 0
    assert main(["verify"]) == 0
    source = project / "app/message.py"
    source.write_bytes(b'print("message")\n')
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify")

    assert code == 1, (out, err)
    assert "T201" in out
    assert "unformatted" in out
    assert source.read_bytes() == b'print("message")\n'


def test_changes_in_a_base_fail_verification_until_synced(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    path = project / "ruff.toml"
    original = path.read_bytes()
    (project / "team.yml").write_bytes(b"ruff: {lint: {select: [F]}}\n")
    assert main(["policy", "check"]) == 1
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify")

    assert code == 1, (out, err)
    assert "ruff.toml  modified" in out
    assert "smelt policy sync" in out
    assert path.read_bytes() == original
    assert main(["policy", "sync"]) == 0
    assert main(["verify"]) == 0
    assert b'"F"' in path.read_bytes()


@pytest.mark.parametrize(
    ("name", "content"),
    [
        pytest.param("ruff.toml", b"line-length = 80\n", id="local"),
        pytest.param(".ruff.toml", b"line-length = 80\n", id="hidden"),
        pytest.param("pyproject.toml", b"[tool.ruff]\n", id="pyproject"),
    ],
)
def test_force_keeps_existing_native_settings(
    project: Path, capsys: pytest.CaptureFixture[str], name: str, content: bytes
) -> None:
    path = project / name
    path.write_bytes(content)
    code, _, err = run_cli(capsys, "policy", "sync", "--force")
    assert code == 2
    assert name in err
    assert path.read_bytes() == content
    assert not (project / ".smelt").exists()
    assert main(["verify"]) == 2


def test_removing_the_section_cannot_leave_ruff_active_unnoticed(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    (project / "smelt.yml").write_bytes(
        b"version: 5\nproject: {root_packages: [app]}\n"
    )
    code, out, err = run_cli(capsys, "verify")
    assert code == 2, (out, err)
    assert "Generated ruff.toml is still active" in out
    assert (project / "ruff.toml").is_file()


def test_sync_refuses_an_incomplete_team_policy(project: Path) -> None:
    (project / "team.yml").write_bytes(b"ruff: [\n")
    assert main(["policy", "sync"]) == 2
    assert not (project / "ruff.toml").exists()
    assert not (project / ".smelt").exists()


def test_verification_leaves_option_validation_to_ruff(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "team.yml").write_bytes(b"ruff: {lint: {select: [NOTARULE]}}\n")
    assert main(["policy", "sync"]) == 0
    code, out, err = run_cli(capsys, "verify")
    assert code == 2, (out, err)
    assert "NOTARULE" in err
    assert "Smelt        1 module" in out
