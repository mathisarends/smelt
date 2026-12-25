from __future__ import annotations

import json
import shutil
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
            "pyproject.toml": '[tool.ruff]\nextend = ".smelt/ruff.toml"\n',
            "smelt.yml": """\
                version: 5
                extends: [.smelt/base.yml]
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


def test_verify_rejects_replaced_ruff_selection_even_when_ruff_passes(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project / "pyproject.toml"
    original = """\
[tool.ruff]
extend = ".smelt/ruff.toml"
[tool.ruff.lint]
select = ["E4", "E7", "E9", "F", "I", "B", "BLE", "UP", "ASYNC", "ANN"]
"""
    config.write_text(original, encoding="utf-8")
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify")

    assert code == 1, (out, err)
    assert "Policy       Ruff rules overridden" in out
    assert "pyproject.toml:4" in out
    assert "ARG" in out
    assert "FBT" in out
    assert 'extend-select = ["ANN"]' in out
    assert "Ruff         0 violations with current settings" in out
    assert "Smelt        1 module" in out
    assert "All checks passed." not in out
    assert config.read_text(encoding="utf-8") == original


def test_verify_points_to_the_intermediate_ruff_file_in_github(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    write_project(
        project,
        {
            ".ruff.toml": 'extend = "config/team.toml"\n',
            "config/team.toml": """\
                extend = "../.smelt/ruff.toml"
                [lint]
                select = ["B", "F"]
                """,
        },
    )
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify", "--format", "github")

    assert code == 1, (out, err)
    assert "::error file=config/team.toml,line=3" in out
    assert "Remove select" in out
    assert "extend-select = []" not in out


def test_verify_allows_deliberate_per_file_replacement(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "ruff.toml").write_text(
        'extend = ".smelt/ruff.toml"\n[lint.per-file-ignores]\n"cli.py" = ["E501"]\n',
        encoding="utf-8",
    )
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify")

    assert code == 0, (out, err)
    assert "ruff.toml:2" in out
    assert "extend-per-file-ignores" in out
    assert "All checks passed." in out


@pytest.mark.parametrize(
    "selection",
    [
        pytest.param('select = ["ALL"]', id="all"),
        pytest.param('extend-select = ["ANN"]', id="additions"),
        pytest.param('ignore = ["FBT"]', id="local-exception"),
    ],
)
def test_verify_preserves_project_ruff_choices(
    project: Path, capsys: pytest.CaptureFixture[str], selection: str
) -> None:
    (project / "ruff.toml").write_text(
        f'extend = ".smelt/ruff.toml"\n[lint]\n{selection}\n', encoding="utf-8"
    )
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    _, out, _ = run_cli(capsys, "verify")

    assert "Policy       up to date" in out
    assert "Missing shared selectors" not in out


def test_verify_allows_shared_selectors_restored_by_the_project(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    base = tomllib.loads((project / ".smelt/ruff.toml").read_text(encoding="utf-8"))
    restored = [
        code
        for code in base["lint"]["select"]
        if code != "F" and not code.startswith("PL")
    ]
    write_project(
        project,
        {
            "team.toml": 'extend = ".smelt/ruff.toml"\n[lint]\nselect = ["F"]\n',
            "ruff.toml": 'extend = "team.toml"\n[lint]\n'
            f"extend-select = {json.dumps([*restored, 'PL'])}\n",
        },
    )
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify")

    assert code == 0, (out, err)
    assert "Policy       up to date" in out
    assert "Missing shared selectors" not in out


@pytest.mark.parametrize("output", ["text", "github"])
def test_verify_reports_all_failures_without_applying_configured_fixes(
    project: Path, capsys: pytest.CaptureFixture[str], output: str
) -> None:
    assert main(["policy", "sync"]) == 0
    source = project / "app/example.py"
    source.write_bytes(b"import os\n\n# reminder\nx=1\n")
    (project / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = ".smelt/ruff.toml"\nfix = true\nfix-only = true\n',
        encoding="utf-8",
    )
    assert main(["policy", "check"]) == 0
    policy = project / ".smelt/base.yml"
    policy.write_bytes(policy.read_bytes() + b"# edit\n")
    capsys.readouterr()

    code, out, err = run_cli(capsys, "verify", "--format", output)

    assert code == 1, (out, err)
    assert ".smelt/base.yml  modified" in out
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
        "version: 5\nproject: {root_packages: [app]}\n", encoding="utf-8"
    )
    (project / ".ruff.toml").write_bytes(b"line-length = 100\n")
    assert main(["policy", "check"]) == 0
    code, out, err = run_cli(capsys, "verify")
    assert code == 1, (out, err)
    assert "extends: [.smelt/base.yml]" in out
    assert 'extend = ".smelt/ruff.toml" in .ruff.toml' in out


def test_verify_detects_removed_headers_on_both_active_copies(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    for path in (project / ".smelt").iterdir():
        path.write_bytes(path.read_bytes().partition(b"\n")[2])
    code, out, err = run_cli(capsys, "verify")
    assert code == 1, (out, err)
    assert ".smelt/base.yml  modified" in out
    assert ".smelt/ruff.toml  modified" in out


def test_private_bases_with_the_same_filenames_do_not_opt_in(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".smelt").mkdir()
    (project / ".smelt/base.yml").write_bytes(b"style: {comments: forbid}\n")
    (project / ".smelt/ruff.toml").write_bytes(
        b'line-length = 100\n[lint]\nselect = ["E"]\n'
    )
    (project / "ruff.toml").write_bytes(
        b'extend = ".smelt/ruff.toml"\n[lint]\nselect = ["F"]\n'
    )
    code, out, err = run_cli(capsys, "verify")
    assert code == 0, (out, err)
    assert "no managed copies" in out
    assert "Missing shared selectors" not in out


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
    assert ".smelt/base.yml  missing" in out
    assert "base.yml" in err
    assert not (project / ".smelt/base.yml").exists()


def test_verify_follows_nested_settings_and_runs_at_the_project_root(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    (project / "ruff.toml").write_bytes(b'extend = "config/team.toml"\n')
    (project / "config").mkdir()
    (project / "config/team.toml").write_bytes(b'extend = "../.smelt/ruff.toml"\n')
    monkeypatch.chdir(project / "app")
    code, out, err = run_cli(capsys, "verify", "--config", "../smelt.yml")
    assert code == 0, (out, err)
    assert "✓ Policy" in out


def test_verify_without_policy_still_fails_on_smelt_findings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "pyproject.toml").write_bytes(b"[tool.ruff]\n")
    (project / "smelt.yml").write_text(
        "version: 5\nproject: {root_packages: [app]}\n"
        "rules: {modeling/prefer-error-name: on}\n",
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
    assert 'uvx --from "smelt-cli[policy]==' in err
    assert '--with "ruff==' in err
    assert "✓ Smelt" in out
    assert "All checks passed." not in out


def test_managed_root_copies_keep_working_until_moved(project: Path) -> None:
    write_project(
        project,
        {
            "smelt.yml": "version: 5\nextends: [smelt.base.yml]\nproject: {root_packages: [app]}\n",
            "pyproject.toml": '[tool.ruff]\nextend = "ruff.base.toml"\n',
            "smelt.base.yml": "# Smelt Policy 0.1.0. `smelt policy sync` writes this file.\n",
        },
    )
    assert main(["policy", "sync"]) == 0
    assert main(["policy", "check"]) == 0
    assert main(["verify"]) == 0
    assert not (project / ".smelt").exists()

    (project / ".smelt").mkdir()
    (project / "smelt.base.yml").rename(project / ".smelt/base.yml")
    (project / "ruff.base.toml").rename(project / ".smelt/ruff.toml")
    write_project(
        project,
        {
            "smelt.yml": "version: 5\nextends: [.smelt/base.yml]\nproject: {root_packages: [app]}\n",
            "pyproject.toml": '[tool.ruff]\nextend = ".smelt/ruff.toml"\n',
        },
    )
    assert main(["policy", "sync"]) == 0
    assert main(["verify"]) == 0
