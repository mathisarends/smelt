from __future__ import annotations

import shutil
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
            "pyproject.toml": '[tool.ruff]\nextend = "ruff.base.toml"\n',
            "smelt.yml": """\
                version: 4
                extends: [smelt.base.yml]
                project: {root_packages: [app]}
                """,
            "app/__init__.py": "",
        },
    )


def test_verify_clean_project(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify")

    assert code == 0, (out, err)
    assert "✓ Policy" in out
    assert "up to date" in out
    assert "✓ Ruff" in out
    assert "0 violations" in out
    assert "✓ Formatting   up to date" in out
    assert "✓ Smelt" in out
    assert "1 module" in out
    assert "All checks passed." in out
    assert not (project / ".ruff_cache").exists()


@pytest.mark.parametrize("output", ["text", "github"])
def test_verify_reports_all_failures_without_applying_configured_fixes(
    project: Path, capsys: pytest.CaptureFixture[str], output: str
) -> None:
    assert main(["policy", "sync"]) == 0
    source = project / "app/example.py"
    source.write_bytes(b"import os\n\n# reminder\nx=1\n")
    (project / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = "ruff.base.toml"\nfix = true\nfix-only = true\n',
        encoding="utf-8",
    )
    assert main(["policy", "check"]) == 0
    policy = project / "smelt.base.yml"
    policy.write_bytes(policy.read_bytes() + b"# edit\n")
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify", "--format", output)

    assert code == 1, (out, err)
    assert "smelt.base.yml  modified" in out
    assert "Sync overwrites edits." in out
    assert "F401" in out
    assert "✗ Formatting" in out
    assert "unformatted: File would be reformatted" in out
    assert "+x = 1" not in out
    assert ("::error title=ruff (unformatted)" in out) == (output == "github")
    assert "layout/forbidden-comment" in out
    assert ("::error" in out) == (output == "github")
    assert "All checks passed." not in out
    assert source.read_bytes() == b"import os\n\n# reminder\nx=1\n"
    assert policy.read_bytes().endswith(b"# edit\n")


def test_verify_rejects_unused_copies_even_when_current(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    (project / "smelt.yml").write_text(
        "version: 4\nproject: {root_packages: [app]}\n", encoding="utf-8"
    )
    (project / ".ruff.toml").write_bytes(b"line-length = 100\n")
    assert main(["policy", "check"]) == 0
    code, out, err = run_cli(capsys, "verify")
    assert code == 1, (out, err)
    assert "extends: [smelt.base.yml]" in out
    assert 'extend = "ruff.base.toml" in .ruff.toml' in out


def test_verify_detects_removed_headers_on_both_active_copies(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    for path in project.glob("*.base.*"):
        path.write_bytes(path.read_bytes().partition(b"\n")[2])
    code, out, err = run_cli(capsys, "verify")
    assert code == 1, (out, err)
    assert "smelt.base.yml  modified" in out
    assert "ruff.base.toml  modified" in out


def test_private_bases_with_the_same_filenames_do_not_opt_in(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "smelt.base.yml").write_bytes(b"style: {comments: forbid}\n")
    (project / "ruff.base.toml").write_bytes(b"line-length = 100\n")
    code, out, err = run_cli(capsys, "verify")
    assert code == 0, (out, err)
    assert "no managed copies" in out


def test_a_broken_ruff_config_does_not_hide_smelt_findings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    (project / "ruff.toml").write_bytes(b"extend = [\n")
    (project / "app/example.py").write_bytes(b"# reminder\n")
    code, out, err = run_cli(capsys, "verify")
    assert code == 2, (out, err)
    assert "cannot read ruff.toml" in out
    assert "layout/forbidden-comment" in out


def test_verify_explains_how_to_restore_missing_copies(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_cli(capsys, "verify")
    assert code == 2, (out, err)
    assert "smelt policy sync" in out
    assert "smelt.base.yml" in err
    assert not (project / "smelt.base.yml").exists()


def test_verify_follows_nested_settings_and_runs_at_the_project_root(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    (project / "ruff.toml").write_bytes(b'extend = "config/team.toml"\n')
    (project / "config").mkdir()
    (project / "config/team.toml").write_bytes(b'extend = "../ruff.base.toml"\n')
    monkeypatch.chdir(project / "app")
    code, out, err = run_cli(capsys, "verify", "--config", "../smelt.yml")
    assert code == 0, (out, err)
    assert "✓ Policy" in out


def test_verify_without_policy_still_fails_on_smelt_warnings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "pyproject.toml").write_bytes(b"[tool.ruff]\n")
    (project / "smelt.yml").write_text(
        "version: 4\nproject: {root_packages: [app]}\n"
        "rules: {modeling/prefer-error-name: warning}\n",
        encoding="utf-8",
    )
    (project / "app/example.py").write_bytes(
        b"class BadException(Exception):\n    pass\n"
    )
    code, out, err = run_cli(capsys, "verify")
    assert code == 1, (out, err)
    assert "no managed copies" in out
    assert "✓ Ruff" in out
    assert "✓ Formatting" in out
    assert "modeling/prefer-error-name" in out


def test_an_outdated_schema_line_fails_the_policy_step(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    config = project / "smelt.yml"
    url = "https://raw.githubusercontent.com/mathisarends/smelt/v0.1.0"
    line = f"# yaml-language-server: $schema={url}/smelt.schema.json\n"
    config.write_text(line + config.read_text(encoding="utf-8"), encoding="utf-8")
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify")

    assert code == 1, (out, err)
    assert "✗ Policy       out of date" in out
    assert "smelt.yml  schema line out of date (0.1.0)" in out
    assert "✓ Smelt" in out
    assert main(["policy", "sync"]) == 0
    assert main(["verify"]) == 0


def test_missing_ruff_explains_the_extra_and_keeps_smelt_running(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    monkeypatch.setattr(shutil, "which", lambda _: None)
    code, out, err = run_cli(capsys, "verify")
    assert code == 2, (out, err)
    assert 'uv add --dev "smelt-cli[policy]"' in err
    assert "✓ Smelt" in out
    assert "All checks passed." not in out
