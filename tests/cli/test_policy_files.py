from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from smelt import __version__
from smelt.cli import main
from smelt.cli.policy_files import ruff_settings
from smelt.config import load_config


def test_smelt_extends_both_packaged_policies() -> None:
    root = Path(__file__).resolve().parents[2]
    assert root / "smelt/policy/base.yml" in load_config(root / "smelt.yml").inputs
    assert root / "smelt/policy/ruff.toml" in ruff_settings(root).bases


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["policy", "sync"]) == 0
    return tmp_path


@pytest.mark.parametrize(
    ("name", "source"),
    [
        pytest.param(".smelt/base.yml", "base.yml", id="smelt"),
        pytest.param(".smelt/ruff.toml", "ruff.toml", id="ruff"),
    ],
)
def test_a_copy_holds_the_packaged_settings_and_names_its_release(
    project: Path, name: str, source: str
) -> None:
    packaged = Path(__file__).resolve().parents[2] / "smelt/policy" / source
    copy = (project / name).read_bytes().decode()
    assert copy.startswith(f"# Smelt Policy {__version__}.")
    expected = packaged.read_text(encoding="utf-8")
    assert copy.replace('"../**/tests/', '"**/tests/').endswith(expected)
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
            "rules: {docs/excess-paragraph-words: {max: 3}}",
            1,
            ["docs/excess-paragraph-words"],
            id="paragraph-limit",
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
        "from pydantic import BaseModel\nclass Model(BaseModel): ...\n",
        encoding="utf-8",
    )
    (project / "app/users.py").write_text(
        "from pydantic import BaseModel\nclass User(BaseModel): ...\n", encoding="utf-8"
    )
    (project / "guide.md").write_text("Here are four words.\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["check", "--format", "json"]) == status

    report = json.loads(capsys.readouterr().out)
    assert [finding["rule"] for finding in report["violations"]] == expected


def test_ruff_keeps_production_checks_and_boolean_call_sites(project: Path) -> None:
    (project / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = ".smelt/ruff.toml"\ntarget-version = "py312"\n',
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


def test_ruff_accepts_the_multiplication_sign_but_not_the_en_dash(
    project: Path,
) -> None:
    (project / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = ".smelt/ruff.toml"\n', encoding="utf-8"
    )
    for name, sign in (("size.py", "\u00d7"), ("option.py", "\u2013")):
        (project / name).write_text(
            f'"""Read 2 {sign} 3."""\n\nTEXT = "2 {sign} 3"  # 2 {sign} 3\n',
            encoding="utf-8",
        )

    assert _ruff_findings() == [
        ("option.py", "RUF001"),
        ("option.py", "RUF002"),
        ("option.py", "RUF003"),
    ]


def test_ruff_keeps_local_imports_and_unused_arguments_visible_outside_contracts(
    project: Path,
) -> None:
    (project / "pyproject.toml").write_text(
        """\
[tool.ruff]
extend = ".smelt/ruff.toml"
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
    ruff = shutil.which("ruff")
    assert ruff is not None
    result = subprocess.run(
        [ruff, "check", "--output-format=json", "."],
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


def test_ruff_keeps_explicit_loops_and_smelt_reasons(project: Path) -> None:
    (project / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = ".smelt/ruff.toml"\n', encoding="utf-8"
    )
    (project / "app.py").write_text(
        """\
def decode(values, decoder):
    decoded = []
    for item in values:
        decoded.append(None if item is None else decoder(item))
    return decoded


async def record(stream, into: list[int]):
    async for event in stream:
        into.append(event)


# smelt: ignore-next[modeling/mutually-exclusive-boolean-parameters] -- the API takes two distinct fields
FLAGS = {}  # smelt: ignore[modeling/anonymous-dict-return] -- the serializer requires this mapping
# A normal comment of this length should still be reported to keep long explanations readable.
""",
        encoding="utf-8",
    )
    assert _ruff_findings() == [("app.py", "E501")]
