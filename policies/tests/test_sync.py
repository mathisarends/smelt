import json
import subprocess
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


def test_sync_and_check_distinguish_the_settings_from_linting(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "invalid.py").write_text("def (", encoding="utf-8")
    assert _run(monkeypatch) == 0
    assert "Run `smelt check` and `ruff check`" in capsys.readouterr().out

    assert _run(monkeypatch, "--check") == 0
    assert f"Smelt and Ruff settings match House Policy {__version__}." in (
        capsys.readouterr().out
    )


def test_the_ruff_copy_is_valid_toml(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(monkeypatch)

    settings = tomllib.loads((project / "ruff.base.toml").read_text(encoding="utf-8"))
    assert "RSE102" in settings["lint"]["select"]


def test_ruff_keeps_production_checks_and_boolean_call_sites(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(monkeypatch)
    (project / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = "ruff.base.toml"\ntarget-version = "py312"\n',
        encoding="utf-8",
    )
    source = """\
import asyncio
import logging

from worker import send

logger = logging.getLogger(__name__)


async def test_flag(flag: bool) -> None:
    async with asyncio.timeout(1):
        while not flag:
            await asyncio.sleep(0)
    try:
        await send(True)
    except Exception as error:
        logger.warning("failed: %s", error, exc_info=True)
"""
    paths = ("app.py", "tests/test_flags.py", "pkg/tests/sub/flags_test.py")
    for path in paths:
        file = project / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source, encoding="utf-8")

    assert _ruff_findings() == [
        ("app.py", "ASYNC110"),
        ("app.py", "FBT001"),
        ("app.py", "FBT003"),
        ("flags_test.py", "FBT003"),
        ("test_flags.py", "FBT003"),
    ]


def test_ruff_keeps_local_imports_and_unused_arguments_visible_outside_contracts(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(monkeypatch)
    (project / "pyproject.toml").write_text(
        """\
[tool.ruff]
extend = "ruff.base.toml"
target-version = "py312"

[tool.ruff.lint]
extend-select = ["TID253"]

[tool.ruff.lint.flake8-tidy-imports]
banned-module-level-imports = ["sounddevice"]
""",
        encoding="utf-8",
    )
    (project / "eager.py").write_text(
        "import sounddevice as sounddevice\n", encoding="utf-8"
    )
    (project / "audio.py").write_text(
        """\
from typing import Protocol, override


class Player(Protocol):
    __slots__ = ()

    def play(self, channel: int) -> None: ...


class Speaker(Player):
    @override
    def play(self, channel: int) -> None:
        import sounddevice

        sounddevice.play([0.0])
""",
        encoding="utf-8",
    )
    (project / "ordinary.py").write_text(
        """\
class Recorder:
    def stop(self, channel: int) -> None:
        import logging

        logging.getLogger(__name__).info("stopped")
""",
        encoding="utf-8",
    )

    assert _ruff_findings() == [
        ("eager.py", "TID253"),
        ("ordinary.py", "ARG002"),
        ("ordinary.py", "PLC0415"),
    ]


def _ruff_findings() -> list[tuple[str, str]]:
    result = subprocess.run(
        ["ruff", "check", "--output-format=json", "."],
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1, result.stderr
    return sorted(
        (Path(item["filename"]).name, item["code"])
        for item in json.loads(result.stdout)
    )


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
