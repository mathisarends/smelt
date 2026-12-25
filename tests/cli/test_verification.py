from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from tests.cli.conftest import run_cli
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    _git(tmp_path, "init", "-q")
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "app"\n',
            "smelt.yml": """\
                version: 5
                extends: [.smelt/base.yml]
                project: {root_packages: [app]}
                architecture: {shared: [app]}
                ruff:
                  lint: {extend-select: [T20]}
                """,
            "app/__init__.py": "",
        },
    )
    assert main(["policy", "sync"]) == 0
    _git(tmp_path, "add", ".")
    return tmp_path


def test_staged_verification_ignores_unstaged_files_and_settings(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _git(repository, "write-tree")
    write_project(
        repository,
        {
            "smelt.yml": "[invalid\n",
            ".smelt/base.yml": "invalid\n",
            "ruff.toml": "[invalid\n",
            "app/__init__.py": 'print( "unstaged" )\n',
            "app/untracked.py": "import os\n",
        },
    )
    source = repository / "app/__init__.py"
    original = source.read_bytes()
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify", "--staged")

    assert code == 0, (out, err)
    assert "All checks passed." in out
    assert "1 module" in out
    assert _git(repository, "write-tree") == before
    assert source.read_bytes() == original


def test_staged_verification_uses_the_index_for_every_check(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = repository / "app/__init__.py"
    source.write_bytes(b'# reminder\nprint( "staged" )\n')
    _git(repository, "add", "app/__init__.py")
    source.write_bytes(b"")
    assert main(["verify"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify", "--staged", "--format", "github")

    assert code == 1, (out, err)
    assert "T201" in out
    assert "unformatted" in out
    assert "layout/forbidden-comment" in out
    assert "::error" in out
    assert "smelt-verify-" not in out
    assert source.read_bytes() == b""


def test_staged_policy_drift_survives_an_unstaged_sync(
    repository: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    editor = repository / "ruff.toml"
    editor.write_bytes(editor.read_bytes() + b"# change\n")
    _git(repository, "add", "ruff.toml")
    assert main(["policy", "sync"]) == 0
    monkeypatch.chdir(repository / "app")
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify", "--staged", "--config", "../smelt.yml")

    assert code == 1, (out, err)
    assert "ruff.toml  modified" in out
    assert "smelt policy sync" in out


def test_staged_ruff_cannot_inherit_from_the_working_tree(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = (repository / "ruff.toml").as_posix()
    (repository / "app/ruff.toml").write_text(
        f'extend = "{target}"\n', encoding="utf-8"
    )
    _git(repository, "add", "app/ruff.toml")
    code, _, err = run_cli(capsys, "verify", "--staged")
    assert code == 2
    assert "inside the Git repository" in err


def test_staged_verification_needs_a_staged_policy(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _git(repository, "rm", "--cached", "smelt.yml")
    code, _, err = run_cli(capsys, "verify", "--staged")
    assert code == 2
    assert "no smelt.yml found in the staged Git index" in err


def _git(root: Path, *args: str) -> bytes:
    git = shutil.which("git")
    if git is None:
        pytest.skip("needs Git for index verification")
    return subprocess.run(
        [git, *args], cwd=root, check=True, capture_output=True, timeout=10
    ).stdout
