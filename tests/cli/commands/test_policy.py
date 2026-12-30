from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt import __version__
from smelt.cli import main
from smelt.config.schema import SCHEMA_ID, schema_url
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
            "pyproject.toml": '[project]\nname = "example"\n',
            "smelt.yml": """\
                version: 5
                extends: [.smelt/base.yml]
                project: {root_packages: [app]}
                style: {imports: absolute}
                """,
            "app/__init__.py": "",
        },
    )


def test_sync_and_check_only_manage_the_smelt_base(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configs = {path: path.read_bytes() for path in project.iterdir() if path.is_file()}
    code, out, _ = run_cli(capsys, "policy", "check")
    assert code == 1
    assert ".smelt/base.yml  missing" in out
    assert "ruff" not in out.lower()
    assert "smelt policy sync" in out
    assert not (project / ".smelt").exists()

    assert main(["policy", "sync"]) == 0
    assert not (project / "smelt.base.yml").exists()
    assert not (project / "ruff.base.toml").exists()
    for path, original in configs.items():
        assert path.read_bytes() == original
    smelt = project / ".smelt/base.yml"
    assert f"# Smelt Policy {__version__}" in smelt.read_text(encoding="utf-8")
    assert "api/prefer-facade-import: on" in smelt.read_text(encoding="utf-8")
    assert not (project / ".smelt/ruff.toml").exists()
    smelt.write_text(
        smelt.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n"
    )
    before = smelt.stat().st_mtime_ns
    assert main(["policy", "check"]) == 0
    assert main(["policy", "sync"]) == 0
    assert smelt.stat().st_mtime_ns == before
    assert b"\r\n" in smelt.read_bytes()


def test_sync_reports_checks_moved_to_optional_packs(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    base = project / ".smelt/base.yml"
    with base.open("a", encoding="utf-8") as file:
        file.write(
            "\n  fastapi/missing-route-contract: on\n  dishka/redundant-provider: off\n"
        )
    code, out, err = run_cli(capsys, "policy", "sync")
    assert code == 0, err
    assert "fastapi/missing-route-contract" in out
    assert "package:smelt-cli/fastapi" in out
    assert "smelt extensions sync" in out
    assert "dishka/redundant-provider" not in out
    assert "fastapi/" not in base.read_text(encoding="utf-8")


def test_projects_choose_export_layout_and_alias_syntax(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()
    choices = (
        "api/deep-reexport",
        "api/misplaced-dunder-all",
        "meta/uncovered-package-facade",
        "typing/prefer-type-statement",
    )
    code, out, err = run_cli(capsys, "rules", "--all", "--format", "json")
    assert code == 0, err
    states = {item["name"]: item["status"] for item in json.loads(out)}
    assert {states[name] for name in choices} == {"off"}
    assert states["api/prefer-facade-import"] == "on"
    assert states["tests/missing-outcome-check"] == "on"
    assert states["typing/untyped-dict-field"] == "on"
    assert states["typing/untyped-dict-return"] == "on"

    code, out, err = run_cli(
        capsys, "rules", "--unconfigured", "--counts", "--format", "json"
    )
    assert code == 0, err
    unconfigured = {item["name"] for item in json.loads(out)}
    assert unconfigured.intersection(choices) == set(choices) - {
        "meta/uncovered-package-facade"
    }

    with (project / "smelt.yml").open("a", encoding="utf-8") as policy:
        policy.write("\nrules:\n")
        for rule in choices:
            policy.write(f"  {rule}: on\n")
    code, out, err = run_cli(capsys, "rules", "--format", "json")
    assert code == 0, err
    states = {item["name"]: item["status"] for item in json.loads(out)}
    assert {states[name] for name in choices} == {"on"}


def test_managed_skill_version_must_match(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    assert main(["skill", "install"]) == 0
    assert main(["policy", "check"]) == 0
    capsys.readouterr()
    marker = project / ".agents/skills/smelt/VERSION"
    marker.write_text("0.34.0\n", encoding="utf-8")
    code, out, err = run_cli(capsys, "policy", "check")
    assert code == 1, (out, err)
    assert ".agents/skills/smelt/VERSION" in out
    assert "0.34.0" in out
    assert "smelt skill install --force" in out
    assert "smelt policy sync" not in out
    assert marker.read_text(encoding="utf-8") == "0.34.0\n"


def test_check_detects_stale_skill_text_with_a_current_version(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    assert main(["skill", "install"]) == 0
    skill = project / ".agents/skills/smelt/SKILL.md"
    skill.write_text("Run smelt verify.\n", encoding="utf-8")
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "check", "--active")

    assert code == 1, (out, err)
    assert ".agents/skills/smelt/SKILL.md" in out
    assert "smelt skill install --force" in out
    assert "smelt policy sync" not in out
    assert "Move your own to smelt.yml" not in out
    assert skill.read_text(encoding="utf-8") == "Run smelt verify.\n"
    assert main(["skill", "install", "--force"]) == 0
    assert main(["policy", "check", "--active"]) == 0


def test_check_accepts_the_bundled_skill_with_windows_line_endings(
    project: Path,
) -> None:
    assert main(["policy", "sync"]) == 0
    assert main(["skill", "install"]) == 0
    skill = project / ".agents/skills/smelt/SKILL.md"
    skill.write_text(
        skill.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n"
    )

    assert main(["policy", "check"]) == 0
    assert b"\r\n" in skill.read_bytes()


def test_check_reports_a_version_marker_without_its_skill(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    assert main(["skill", "install"]) == 0
    (project / ".agents/skills/smelt/SKILL.md").unlink()
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "check")

    assert code == 1, (out, err)
    assert ".agents/skills/smelt/SKILL.md  missing" in out
    assert "smelt skill install" in out
    assert "--force" not in out


def test_sync_works_while_the_project_still_extends_a_package_base(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project / "smelt.yml"
    text = config.read_text(encoding="utf-8")
    config.write_text(
        text.replace(".smelt/base.yml", "pkg:house_policy/base.yml"), encoding="utf-8"
    )

    code, _, err = run_cli(capsys, "check")
    assert code == 2
    assert "run `smelt policy sync` and set extends: [.smelt/base.yml]" in err

    assert main(["policy", "sync"]) == 0
    config.write_text(text, encoding="utf-8")
    capsys.readouterr()
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert "extends .smelt/base.yml" in out


def test_show_lists_sources_and_only_project_settings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "show")

    assert code == 0, err
    assert f"Smelt Policy {__version__}" in out
    assert "extends .smelt/base.yml" in out
    assert "ruff" not in out.lower()
    assert 'style.imports = "absolute"' in out
    assert "api/prefer-facade-import" not in out
    assert "example" not in out


def test_policy_never_reads_or_replaces_ruff_files(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "pyproject.toml": '[tool.ruff]\nextend = ".smelt/ruff.toml"\n',
            "ruff.toml": "extend = [\n",
            ".smelt/ruff.toml": "# Smelt Policy 0.35.0. `smelt policy sync` writes this file.\n",
            "ruff.base.toml": "# Smelt Policy 0.36.0. `smelt policy sync` writes this file.\n",
        },
    )
    files = {path: path.read_bytes() for path in project.rglob("*.toml")}

    for action in (["sync"], ["check", "--active"], ["show"], ["sync", "--force"]):
        code, out, err = run_cli(capsys, "policy", *action)
        assert code == 0, (out, err)
        assert "ruff" not in out.lower()
        assert {path: path.read_bytes() for path in project.rglob("*.toml")} == files
    assert (project / ".smelt/base.yml").is_file()


def test_check_can_require_the_project_to_extend_the_copy(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    config = project / "smelt.yml"
    team = project / "team.yml"
    team.write_text("rules: {}\n", encoding="utf-8")
    original = "version: 5\nextends: [team.yml]\nproject: {root_packages: [app]}\n"
    config.write_text(original, encoding="utf-8")
    capsys.readouterr()

    assert main(["policy", "check"]) == 0
    code, out, err = run_cli(capsys, "policy", "check", "--active")
    assert code == 1, (out, err)
    assert "smelt.yml does not load .smelt/base.yml" in out
    assert "extends: [.smelt/base.yml]" in out
    assert config.read_text(encoding="utf-8") == original

    team.write_text("extends: [.smelt/base.yml]\n", encoding="utf-8")
    assert main(["policy", "check", "--active"]) == 0


def test_active_check_reports_a_missing_copy_before_loading_the_config(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_cli(capsys, "policy", "check", "--active")
    assert code == 1, (out, err)
    assert ".smelt/base.yml  missing" in out
    assert "smelt policy sync" in out
    assert not (project / ".smelt").exists()


def test_show_marks_settings_that_only_repeat_the_base(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "smelt.yml": """\
                version: 5
                extends: [.smelt/base.yml]
                project: {root_packages: [app]}
                rules:
                  idioms/forbidden-broad-suppress: on
                  docs/excess-instruction-words: {state: on, max: 350}
                """
        },
    )
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "show")

    assert code == 0, err
    limit = "rules.docs/excess-instruction-words"
    lines = [line.strip() for line in out.splitlines()]
    assert 'rules.idioms/forbidden-broad-suppress = "on"  (redundant)' in lines, out
    assert f'{limit}.state = "on"  (redundant)' in lines
    assert f"{limit}.max = 350" in lines
    assert 'project.root_packages = ["app"]' in lines
    assert "Redundant settings: 2." in out


def test_check_fails_until_redundant_settings_are_deleted(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project / "smelt.yml"
    original = config.read_text(encoding="utf-8")
    config.write_text(
        f"{original}rules:\n"
        "  idioms/forbidden-broad-suppress: on\n"
        "  docs/excess-instruction-words: {max: 350}\n",
        encoding="utf-8",
    )
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "check")

    assert code == 1, (out, err)
    assert 'rules.idioms/forbidden-broad-suppress = "on"  (redundant)' in out
    assert "excess-instruction-words" not in out
    assert "Redundant settings: 1." in out
    assert "up to date" not in out

    config.write_text(
        f"{original}rules:\n  docs/excess-instruction-words: {{max: 350}}\n",
        encoding="utf-8",
    )
    assert main(["policy", "check"]) == 0


def test_check_names_the_member_with_a_redundant_setting(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["members/*"]\n',
            "smelt.yml": """\
                version: 5
                extends: [.smelt/base.yml]
                project: {workspace: uv}
                """,
            "members/api/pyproject.toml": '[project]\nname = "api"\n',
            "members/api/api/__init__.py": "",
            "members/api/smelt.yml": """\
                rules: {idioms/forbidden-broad-suppress: on}
                """,
        },
    )
    assert main(["policy", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "check")

    assert code == 1, (out, err)
    assert "Smelt   members/api/smelt.yml" in out
    assert "Smelt   smelt.yml" not in out
    assert 'rules.idioms/forbidden-broad-suppress = "on"  (redundant)' in out


def test_show_distinguishes_dropped_options_and_extendable_lists(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "smelt.yml": """\
        version: 5
        extends: [.smelt/base.yml]
        project: {root_packages: [app]}
        style:
          forbidden_class_affixes: [Base, Abstract, Impl, Api]
          forbidden_names: [helpers, util, extras]
        rules:
          tests/unbounded-wait: on
          tests/independent-case-loop: off
        """
        },
    )
    assert main(["policy", "sync"]) == 0
    before = (project / "smelt.yml").read_bytes()
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert 'tests/unbounded-wait = "on"  (drops polling_loops: true)' in out
    assert "drops exception_loops" not in out
    assert '{extend: ["Api"]}' in out
    assert out.count("{extend:") == 1
    assert (project / "smelt.yml").read_bytes() == before


def _schema_line(version: str) -> str:
    url = "https://raw.githubusercontent.com/mathisarends/smelt"
    return f"# yaml-language-server: $schema={url}/{version}/smelt.schema.json\n"


def test_sync_raises_the_schema_line_of_the_root_and_its_members(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = "version: 5\nextends: [.smelt/base.yml]\nproject: {workspace: uv}\n"
    write_project(
        project,
        {
            "pyproject.toml": """\
                [tool.uv.workspace]
                members = ["members/*"]
                """,
            "smelt.yml": _schema_line("v0.1.0") + root,
            "members/api/pyproject.toml": '[project]\nname = "api"\n',
            "members/api/api/__init__.py": "",
            "members/web/pyproject.toml": '[project]\nname = "web"\n',
            "members/web/web/__init__.py": "",
            "members/web/smelt.yml": f"# yaml-language-server: $schema={schema_url(__version__)}\n"
            + "rules: {}\n",
        },
    )
    member = project / "members/api/smelt.yml"
    member.write_bytes(
        (_schema_line("v0.2.0") + "rules: {}\n").replace("\n", "\r\n").encode()
    )
    current = (project / "members/web/smelt.yml").read_bytes()
    code, out, _ = run_cli(capsys, "policy", "check")
    assert code == 1
    assert "  smelt.yml  schema line out of date (0.1.0)" in out

    assert main(["policy", "sync"]) == 0

    expected = f"# yaml-language-server: $schema={schema_url(__version__)}\n"
    assert (project / "smelt.yml").read_text(encoding="utf-8") == expected + root
    assert (
        member.read_bytes() == (expected + "rules: {}\n").replace("\n", "\r\n").encode()
    )
    assert (project / "members/web/smelt.yml").read_bytes() == current
    assert main(["policy", "check"]) == 0


def test_check_names_an_outdated_schema_line_of_a_member(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["members/*"]\n',
            "smelt.yml": "version: 5\nproject: {workspace: uv}\n",
            "members/api/pyproject.toml": '[project]\nname = "api"\n',
            "members/api/smelt.yml": "rules: {}\n",
        },
    )
    assert main(["policy", "sync"]) == 0
    member = project / "members/api/smelt.yml"
    outdated = _schema_line("v0.2.0") + "rules: {}\n"
    member.write_text(outdated, encoding="utf-8")
    capsys.readouterr()

    code, out, _ = run_cli(capsys, "policy", "check")

    assert code == 1
    assert "members/api/smelt.yml  schema line out of date (0.2.0)" in out
    assert ".smelt/base.yml" not in out
    assert member.read_text(encoding="utf-8") == outdated


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(
            f"# yaml-language-server: $schema={SCHEMA_ID}\n", id="main-branch"
        ),
        pytest.param(
            "# yaml-language-server: $schema=./smelt.schema.json\n", id="local-path"
        ),
        pytest.param(
            _schema_line("v0.1.0").replace("raw.githubusercontent.com", "example.com"),
            id="other-host",
        ),
        pytest.param("", id="no-line"),
    ],
)
def test_other_schema_lines_stay_untouched(project: Path, line: str) -> None:
    config = project / "smelt.yml"
    text = line + config.read_text(encoding="utf-8")
    config.write_text(text, encoding="utf-8")

    assert main(["policy", "sync"]) == 0

    assert main(["policy", "check"]) == 0
    assert config.read_text(encoding="utf-8") == text


def test_old_version_and_edits_are_reported_without_repairing_them(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    smelt = project / ".smelt/base.yml"
    original = smelt.read_text(encoding="utf-8")
    old = original.replace(__version__, "0.1.0", 1)
    smelt.write_text(old, encoding="utf-8")

    code, out, _ = run_cli(capsys, "policy", "check")

    assert code == 1
    assert "out of date (0.1.0)" in out
    assert smelt.read_text(encoding="utf-8") == old
    smelt.write_text(original + "# local\n", encoding="utf-8")
    code, out, _ = run_cli(capsys, "policy", "check")
    assert code == 1
    assert ".smelt/base.yml  modified" in out
    assert "Sync overwrites edits" in out
    assert smelt.read_text(encoding="utf-8") == original + "# local\n"
    assert main(["policy", "sync"]) == 0
    assert smelt.read_text(encoding="utf-8") == original
    assert main(["policy", "check"]) == 0


def test_sync_preserves_an_existing_unmanaged_file_until_explicitly_replaced(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    local = project / ".smelt/base.yml"
    local.parent.mkdir()
    local.write_bytes(b"rules: {}\n")

    code, _, err = run_cli(capsys, "policy", "sync")

    assert code == 2
    assert "--force" in err
    assert local.read_bytes() == b"rules: {}\n"
    assert main(["policy", "sync", "--force"]) == 0
    assert main(["policy", "check"]) == 0


def test_explicit_config_syncs_beside_the_config_from_another_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project / "app")
    assert main(["policy", "sync", "--config", "../smelt.yml"]) == 0
    assert main(["--config", "../smelt.yml", "policy", "check"]) == 0
    assert (project / ".smelt/base.yml").is_file()
    assert not (project / "app/.smelt/base.yml").exists()


def test_workspace_member_uses_the_root_base(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        project,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["members/*"]\n',
            "smelt.yml": "version: 5\nproject: {workspace: uv}\n",
            "members/app/pyproject.toml": '[project]\nname = "app"\n',
            "members/app/app/__init__.py": "",
        },
    )
    monkeypatch.chdir(project / "members/app")
    assert main(["policy", "sync"]) == 0
    assert main(["policy", "check"]) == 0
    assert (project / ".smelt/base.yml").is_file()
    assert not (project / "members/app/.smelt/base.yml").exists()


def test_sync_requires_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["policy", "sync"]) == 2
    assert not (tmp_path / ".smelt/base.yml").exists()


def test_sync_refuses_ambiguous_managed_copies(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["policy", "sync"]) == 0
    legacy = project / "smelt.base.yml"
    original = (project / ".smelt/base.yml").read_bytes() + b"# local\n"
    legacy.write_bytes(original)

    code, _, err = run_cli(capsys, "policy", "sync", "--force")

    assert code == 2
    assert "both at the root and in .smelt/" in err
    assert legacy.read_bytes() == original


def test_sync_preserves_existing_debt_and_private_root_files(project: Path) -> None:
    directory = project / ".smelt"
    directory.mkdir()
    debt = directory / "debt.json"
    debt.write_bytes(b"[]\n")
    private = project / "ruff.base.toml"
    private.write_bytes(b"line-length = 100\n")

    assert main(["policy", "sync"]) == 0

    assert private.read_bytes() == b"line-length = 100\n"
    assert debt.read_bytes() == b"[]\n"
    assert not (directory / "ruff.toml").exists()
    assert main(["policy", "check"]) == 0


def test_sync_rejects_a_linked_policy_directory(project: Path) -> None:
    other = project / "other"
    other.mkdir()
    try:
        (project / ".smelt").symlink_to(other, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Directory symlinks unavailable: {exc}")

    assert main(["policy", "sync", "--force"]) == 2
    assert not list(other.iterdir())


def test_sync_explains_how_to_retire_the_house_policy_base(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = project / "smelt.base.yml"
    header = "# House Policy 0.34.0. `house-policy sync` writes this file.\n"
    old.write_text(header + "# Deviations belong in smelt.yml.\n", encoding="utf-8")
    code, _, err = run_cli(capsys, "policy", "sync")
    assert code == 2
    assert "smelt.base.yml" in err
    assert "ruff" not in err.lower()
    assert "smelt policy sync" in err
    assert old.read_text(encoding="utf-8").startswith(header)
    old.rename(project / "smelt.base.yml.bak")
    assert main(["policy", "sync"]) == 0
    assert (project / ".smelt/base.yml").is_file()


def test_managed_root_copy_keeps_working_until_moved(project: Path) -> None:
    base = project / "smelt.base.yml"
    base.write_text(
        "# Smelt Policy 0.35.0. `smelt policy sync` writes this file.\n",
        encoding="utf-8",
    )
    config = project / "smelt.yml"
    original = config.read_text(encoding="utf-8")
    config.write_text(original.replace(".smelt/base.yml", base.name), encoding="utf-8")
    assert main(["policy", "sync"]) == 0
    assert main(["policy", "check", "--active"]) == 0
    assert not (project / ".smelt").exists()
    (project / ".smelt").mkdir()
    base.rename(project / ".smelt/base.yml")
    config.write_text(original, encoding="utf-8")
    assert main(["policy", "check", "--active"]) == 0


@pytest.mark.parametrize("managed", [True, False], ids=["managed", "handwritten"])
def test_retired_selector_points_to_the_owner_of_the_base(
    project: Path, capsys: pytest.CaptureFixture[str], managed: bool
) -> None:
    header = (
        "# Smelt Policy 0.37.0. `smelt policy sync` writes this file.\n"
        if managed
        else ""
    )
    write_project(
        project,
        {
            ".smelt/base.yml": header
            + "version: 5\nrules: {complexity/inline-call-argument: on}\n"
        },
    )
    code, out, _ = run_cli(capsys, "check", "--format", "json")
    assert code == 2
    error = json.loads(out)["error"]["config"]
    assert error["file"] == ".smelt/base.yml"
    [issue] = error["issues"]
    assert ("smelt policy sync" in issue["message"]) is managed
    assert ("smelt config migrate" in issue["message"]) is not managed


def test_managed_base_does_not_redirect_a_project_ignore_to_sync(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            ".smelt/base.yml": "# Smelt Policy 0.37.0. `smelt policy sync` writes this file.\n"
            "version: 5\nrules: {complexity/inline-call-argument: on}\n",
            "smelt.yml": "version: 5\nextends: [.smelt/base.yml]\n"
            "project: {root_packages: [app]}\nignore:\n"
            "  - {rule: idioms/prefer-callable-instance, paths: [app/api.py], reason: legacy}\n",
        },
    )
    code, _, error = run_cli(capsys, "check")
    assert code == 2
    assert error.index("smelt policy sync") < error.index(
        "smelt config migrate --write"
    )
    assert "ignore[0].rule" in error
