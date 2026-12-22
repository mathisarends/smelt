import sys
import tomllib
from pathlib import Path

import pytest

from house_policy import __version__, sync

_PACKAGE = Path(sync.__file__).parent


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _run(monkeypatch: pytest.MonkeyPatch, *options: str) -> int:
    monkeypatch.setattr(sys, "argv", ["house-policy", "sync", *options])
    return sync.main()


@pytest.mark.parametrize(
    ("name", "source"),
    [("smelt.base.yml", "base.yml"), ("ruff.base.toml", "ruff.toml")],
)
def test_a_copy_holds_the_packaged_settings_and_names_its_release(
    project: Path, monkeypatch: pytest.MonkeyPatch, name: str, source: str
) -> None:
    assert _run(monkeypatch) == 0

    copy = (project / name).read_bytes().decode()
    assert copy.startswith(f"# House Policy {__version__}.")
    assert copy.endswith((_PACKAGE / source).read_text(encoding="utf-8"))
    assert _run(monkeypatch, "--check") == 0


def test_the_ruff_copy_is_valid_toml(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(monkeypatch)

    settings = tomllib.loads((project / "ruff.base.toml").read_text(encoding="utf-8"))
    assert "RSE102" in settings["lint"]["select"]


def test_a_copy_with_windows_line_ends_is_up_to_date(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(monkeypatch)
    copy = project / "ruff.base.toml"
    copy.write_text(copy.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n")

    assert _run(monkeypatch, "--check") == 0
    assert _run(monkeypatch) == 0
    assert b"\r\n" in copy.read_bytes()


def test_the_check_reports_an_edited_and_a_missing_copy_without_writing(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _run(monkeypatch)
    edited, missing = project / "smelt.base.yml", project / "ruff.base.toml"
    text = edited.read_text(encoding="utf-8").replace(": error", ": off")
    edited.write_text(text, encoding="utf-8")
    missing.unlink()
    capsys.readouterr()

    assert _run(monkeypatch, "--check") == 1

    assert capsys.readouterr().out.splitlines() == [
        f"smelt.base.yml differs from House Policy {__version__}",
        f"ruff.base.toml is missing for House Policy {__version__}",
        "Run `house-policy sync` and commit the result.",
    ]
    assert edited.read_text(encoding="utf-8") == text
    assert not missing.exists()


def test_a_folder_without_a_project_gets_no_copies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    assert _run(monkeypatch) == 2
    assert list(tmp_path.iterdir()) == []
