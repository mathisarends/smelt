from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt import __version__
from smelt.cli import main
from smelt.config import load_config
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
                version: 6
                extends: [.smelt/style.yml]
                project: {root_packages: [app]}
                rules:
                  layout/import-style-convention: {style: absolute}
                """,
            "app/__init__.py": "",
        },
    )


def test_sync_and_check_only_manage_the_style_copy(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configs = {path: path.read_bytes() for path in project.iterdir() if path.is_file()}
    code, out, _ = run_cli(capsys, "style", "sync", "--check")
    assert code == 1
    assert ".smelt/style.yml  missing" in out
    assert "Remove this check if the project does not use the House Style." in out
    assert "ruff" not in out.lower()
    assert "smelt style sync" in out
    assert not (project / ".smelt").exists()

    assert main(["style", "sync"]) == 0
    assert not (project / "smelt.base.yml").exists()
    assert not (project / "ruff.base.toml").exists()
    for path, original in configs.items():
        assert path.read_bytes() == original
    smelt = project / ".smelt/style.yml"
    assert f"# Smelt House Style {__version__}" in smelt.read_text(encoding="utf-8")
    assert "api/prefer-facade-import: on" in smelt.read_text(encoding="utf-8")
    assert not (project / ".smelt/ruff.toml").exists()
    smelt.write_text(
        smelt.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n"
    )
    before = smelt.stat().st_mtime_ns
    assert main(["policy", "check"]) == 0
    assert main(["style", "sync"]) == 0
    assert smelt.stat().st_mtime_ns == before
    assert b"\r\n" in smelt.read_bytes()


def test_projects_choose_export_layout_and_alias_syntax(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["style", "sync"]) == 0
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
    assert unconfigured.intersection(choices) == set(choices)

    with (project / "smelt.yml").open("a", encoding="utf-8") as policy:
        for rule in choices:
            policy.write(f"  {rule}: on\n")
    code, out, err = run_cli(capsys, "rules", "--format", "json")
    assert code == 0, err
    states = {item["name"]: item["status"] for item in json.loads(out)}
    assert {states[name] for name in choices} == {"on"}


@pytest.mark.parametrize(
    "boundaries",
    [
        pytest.param("", id="no-architecture"),
        pytest.param(
            "architecture: {shared: [app]}\nrules: {architecture/import-cycle: on}\n",
            id="project-architecture",
        ),
    ],
)
def test_adopting_style_preserves_all_architecture_settings(
    project: Path, capsys: pytest.CaptureFixture[str], boundaries: str
) -> None:
    config = project / "smelt.yml"
    original = "version: 6\nproject: {root_packages: [app]}\n" + boundaries
    config.write_text(original, encoding="utf-8")
    assert main(["style", "sync"]) == 0
    capsys.readouterr()
    show = ("architecture", "show", "--format", "json")
    code, before, error = run_cli(capsys, *show)
    assert code == 0, error

    config.write_text(original + "extends: .smelt/style.yml\n", encoding="utf-8")
    code, after, error = run_cli(capsys, *show)
    assert code == 0, error
    assert json.loads(after) == json.loads(before)


def test_adopting_style_does_not_require_package_facades(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "app/jobs/__init__.py": "",
            "app/jobs/worker.py": "def start(): ...\n",
            "app/api.py": "from app.jobs.worker import start\n",
            "app/cli.py": "from app.jobs.worker import start\n",
            "app/web.py": "from app.jobs.worker import start\n",
        },
    )
    assert main(["style", "sync"]) == 0
    capsys.readouterr()
    code, out, error = run_cli(capsys, "architecture", "check", "--format", "json")
    assert code == 0, error
    assert json.loads(out)["violations"] == []

    with (project / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write("  meta/uncovered-package-facade: on\n")
    code, out, error = run_cli(capsys, "architecture", "check", "--format", "json")
    assert code == 1, error
    assert [item["rule"] for item in json.loads(out)["violations"]] == [
        "meta/uncovered-package-facade"
    ]


def test_managed_skill_version_must_match(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["style", "sync"]) == 0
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
    assert "smelt style sync" not in out
    assert marker.read_text(encoding="utf-8") == "0.34.0\n"


def test_check_detects_stale_skill_text_with_a_current_version(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["style", "sync"]) == 0
    assert main(["skill", "install"]) == 0
    skill = project / ".agents/skills/smelt/SKILL.md"
    skill.write_text("Run smelt verify.\n", encoding="utf-8")
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "check", "--active")

    assert code == 1, (out, err)
    assert ".agents/skills/smelt/SKILL.md" in out
    assert "smelt skill install --force" in out
    assert "smelt style sync" not in out
    assert "Move your own to smelt.yml" not in out
    assert skill.read_text(encoding="utf-8") == "Run smelt verify.\n"
    assert main(["skill", "install", "--force"]) == 0
    assert main(["policy", "check", "--active"]) == 0


def test_check_accepts_the_bundled_skill_with_windows_line_endings(
    project: Path,
) -> None:
    assert main(["style", "sync"]) == 0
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
    assert main(["style", "sync"]) == 0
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
        text.replace(".smelt/style.yml", "pkg:house_policy/base.yml"), encoding="utf-8"
    )

    code, _, err = run_cli(capsys, "check")
    assert code == 2
    assert "run `smelt style sync` and set extends: [.smelt/style.yml]" in err

    assert main(["style", "sync"]) == 0
    config.write_text(text, encoding="utf-8")
    capsys.readouterr()
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert "extends .smelt/style.yml" in out


def test_show_lists_sources_and_only_project_settings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["style", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "show")

    assert code == 0, err
    assert f"Smelt House Style {__version__}" in out
    assert "extends .smelt/style.yml" in out
    assert "ruff" not in out.lower()
    assert 'rules.layout/import-style-convention.style = "absolute"' in out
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
    assert (project / ".smelt/style.yml").is_file()


def test_check_can_require_the_project_to_extend_the_copy(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["style", "sync"]) == 0
    config = project / "smelt.yml"
    team = project / "team.yml"
    team.write_text("rules: {}\n", encoding="utf-8")
    original = "version: 5\nextends: [team.yml]\nproject: {root_packages: [app]}\n"
    config.write_text(original, encoding="utf-8")
    capsys.readouterr()

    assert main(["policy", "check"]) == 0
    code, out, err = run_cli(capsys, "policy", "check", "--active")
    assert code == 1, (out, err)
    assert "smelt.yml does not load .smelt/style.yml" in out
    assert "extends: [.smelt/style.yml]" in out
    assert config.read_text(encoding="utf-8") == original

    team.write_text("extends: [.smelt/style.yml]\n", encoding="utf-8")
    assert main(["policy", "check", "--active"]) == 0


def test_active_check_reports_a_missing_copy_before_loading_the_config(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_cli(capsys, "policy", "check", "--active")
    assert code == 1, (out, err)
    assert ".smelt/style.yml  missing" in out
    assert "smelt style sync" in out
    assert not (project / ".smelt").exists()


@pytest.mark.parametrize(
    ("path", "edit", "expected"),
    [
        pytest.param(
            ".agents/skills/smelt/VERSION",
            (__version__, "0.40.0"),
            (
                ".agents/skills/smelt/VERSION  out of date (0.40.0)",
                "smelt skill install --force",
            ),
            id="skill",
        ),
        pytest.param(
            "smelt.yml",
            (
                "version: 6",
                "# yaml-language-server: $schema=https://raw.githubusercontent.com/"
                "mathisarends/smelt/v0.40.0/smelt.schema.json\nversion: 6",
            ),
            (
                "smelt.yml  schema line out of date (0.40.0)",
                "smelt config migrate --write",
            ),
            id="schema-line",
        ),
        pytest.param(
            "smelt.yml",
            ("rules:\n", "rules:\n  idioms/forbidden-broad-suppress: on\n"),
            (
                'rules.idioms/forbidden-broad-suppress = "on"  (redundant)',
                "Delete them.",
            ),
            id="redundant-setting",
        ),
    ],
)
def test_active_sync_check_covers_the_whole_smelt_setup(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    path: str,
    edit: tuple[str, str],
    expected: tuple[str, str],
) -> None:
    assert main(["style", "sync"]) == 0
    assert main(["skill", "install"]) == 0
    assert main(["style", "sync", "--check", "--active"]) == 0
    file = project / path
    file.write_text(
        file.read_text(encoding="utf-8").replace(*edit, 1), encoding="utf-8"
    )
    capsys.readouterr()

    code, out, err = run_cli(capsys, "style", "sync", "--check", "--active")

    assert code == 1, (out, err)
    assert all(text in out for text in expected)
    assert run_cli(capsys, "policy", "check", "--active") == (code, out, err)
    assert main(["style", "sync", "--check"]) == 0


def test_active_sync_check_does_not_require_an_installed_skill(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["style", "sync"]) == 0
    assert not (project / ".agents").exists()
    capsys.readouterr()

    code, out, err = run_cli(capsys, "style", "sync", "--check", "--active")

    assert code == 0, (out, err)
    assert "skill" not in out


@pytest.mark.parametrize(
    ("extends", "team", "advised"),
    [
        pytest.param("[.smelt/style.yml]", "{}", False, id="direct"),
        pytest.param(
            "[team.yml]", "extends: [.smelt/style.yml]", False, id="through-a-base"
        ),
        pytest.param("[team.yml]", "{}", True, id="missing"),
        pytest.param("[pkg:house_policy/base.yml]", "{}", True, id="unreadable"),
    ],
)
def test_first_sync_recommends_extends_only_while_the_entry_is_missing(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    extends: str,
    team: str,
    advised: bool,
) -> None:
    (project / "team.yml").write_text(f"{team}\n", encoding="utf-8")
    config = project / "smelt.yml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("[.smelt/style.yml]", extends),
        encoding="utf-8",
    )

    code, out, err = run_cli(capsys, "style", "sync")

    assert code == 0, err
    assert "Wrote .smelt/style.yml" in out
    assert ("add .smelt/style.yml to extends" in out) is advised


def test_show_marks_settings_that_only_repeat_the_base(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "smelt.yml": """\
                version: 5
                extends: [.smelt/style.yml]
                project: {root_packages: [app]}
                rules:
                  idioms/forbidden-broad-suppress: on
                  complexity/excess-boolean-terms: {state: on, max: 5}
                """
        },
    )
    assert main(["style", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "show")

    assert code == 0, err
    limit = "rules.complexity/excess-boolean-terms"
    lines = [line.strip() for line in out.splitlines()]
    assert 'rules.idioms/forbidden-broad-suppress = "on"  (redundant)' in lines, out
    assert f'{limit}.state = "on"  (redundant)' in lines
    assert f"{limit}.max = 5" in lines
    assert 'project.root_packages = ["app"]' in lines
    assert "Redundant settings: 2." in out


def test_check_fails_until_redundant_settings_are_deleted(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project / "smelt.yml"
    original = config.read_text(encoding="utf-8")
    config.write_text(
        f"{original}"
        "  idioms/forbidden-broad-suppress: on\n"
        "  complexity/excess-boolean-terms: {max: 5}\n",
        encoding="utf-8",
    )
    assert main(["style", "sync"]) == 0
    capsys.readouterr()

    code, out, err = run_cli(capsys, "policy", "check")

    assert code == 1, (out, err)
    assert 'rules.idioms/forbidden-broad-suppress = "on"  (redundant)' in out
    assert "excess-boolean-terms" not in out
    assert "Redundant settings: 1." in out
    assert "up to date" not in out

    config.write_text(
        f"{original}  complexity/excess-boolean-terms: {{max: 5}}\n",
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
                extends: [.smelt/style.yml]
                project: {workspace: uv}
                """,
            "members/api/pyproject.toml": '[project]\nname = "api"\n',
            "members/api/api/__init__.py": "",
            "members/api/smelt.yml": """\
                rules: {idioms/forbidden-broad-suppress: on}
                """,
        },
    )
    assert main(["style", "sync"]) == 0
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
        version: 6
        extends: [.smelt/style.yml]
        project: {root_packages: [app]}
        rules:
          modeling/forbidden-class-affix: {affixes: [Base, Abstract, Impl, Api]}
          layout/module-name-convention: {forbidden_names: [helpers, util, extras]}
          tests/unbounded-wait: on
          tests/independent-case-loop: off
        """
        },
    )
    assert main(["style", "sync"]) == 0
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
    root = "version: 5\nextends: [.smelt/style.yml]\nproject: {workspace: uv}\n"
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
    assert ".smelt/style.yml" not in out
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
    assert main(["style", "sync"]) == 0
    smelt = project / ".smelt/style.yml"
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
    assert ".smelt/style.yml  modified" in out
    assert "Sync overwrites edits" in out
    assert smelt.read_text(encoding="utf-8") == original + "# local\n"
    assert main(["style", "sync"]) == 0
    assert smelt.read_text(encoding="utf-8") == original
    assert main(["policy", "check"]) == 0


def test_sync_preserves_an_existing_unmanaged_file_until_explicitly_replaced(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    local = project / ".smelt/style.yml"
    local.parent.mkdir()
    local.write_bytes(b"rules: {}\n")

    code, _, err = run_cli(capsys, "style", "sync")

    assert code == 2
    assert "--force" in err
    assert local.read_bytes() == b"rules: {}\n"
    assert main(["style", "sync", "--force"]) == 0
    assert main(["policy", "check"]) == 0


def test_explicit_config_syncs_beside_the_config_from_another_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project / "app")
    assert main(["style", "sync", "--config", "../smelt.yml"]) == 0
    assert main(["--config", "../smelt.yml", "policy", "check"]) == 0
    assert (project / ".smelt/style.yml").is_file()
    assert not (project / "app/.smelt/style.yml").exists()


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
    assert main(["style", "sync"]) == 0
    assert main(["policy", "check"]) == 0
    assert (project / ".smelt/style.yml").is_file()
    assert not (project / "members/app/.smelt/style.yml").exists()


def test_sync_requires_a_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    assert main(["style", "sync"]) == 2
    assert not (tmp_path / ".smelt/style.yml").exists()


def test_sync_preserves_existing_debt_and_private_root_files(project: Path) -> None:
    directory = project / ".smelt"
    directory.mkdir()
    debt = directory / "debt.json"
    debt.write_bytes(b"[]\n")
    private = project / "ruff.base.toml"
    private.write_bytes(b"line-length = 100\n")

    assert main(["style", "sync"]) == 0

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

    assert main(["style", "sync", "--force"]) == 2
    assert not list(other.iterdir())


def test_migration_keeps_the_old_base_and_its_import_permissions(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "smelt.yml": "version: 5\nextends: [.smelt/base.yml]\nproject: {root_packages: [app]}\n",
            ".smelt/base.yml": (
                "# Smelt Policy 0.41.0. `smelt policy sync` writes this file.\n"
                "architecture:\n  shared: [app]\n  third_party: {app: [sqlalchemy]}\n"
                "style: {imports: absolute}\n"
                "rules:\n  architecture/import-cycle: off\n"
                "  complexity/excess-positional-parameters: {state: on, max: 5}\n"
            ),
        },
    )
    config = project / "smelt.yml"
    previous = load_config(config).config
    base = project / ".smelt/base.yml"
    original = base.read_bytes()
    code, out, error = run_cli(capsys, "config", "migrate")
    assert code == 0, error
    assert "project-owned" in out
    assert base.read_bytes() == original
    assert main(["config", "migrate", "--write"]) == 0
    migrated = base.read_bytes()
    assert migrated.startswith(b"# Project settings preserved from Smelt Policy")
    assert main(["style", "sync"]) == 0
    assert main(["style", "sync", "--check", "--active"]) == 1
    assert base.read_bytes() == migrated
    actual = load_config(config).config
    assert actual.version == 6
    assert actual.architecture == previous.architecture
    assert actual.style == previous.style
    assert actual.rules["architecture/import-cycle"] == "off"
    assert actual.structure.max_positional_parameters == 5


@pytest.mark.parametrize("filename", ["smelt.base.yml", ".smelt/base.yml"])
def test_style_sync_leaves_previous_bases_in_the_project(
    project: Path, filename: str
) -> None:
    base = project / filename
    base.parent.mkdir(exist_ok=True)
    original = (
        b"# Smelt Policy 0.37.0. `smelt policy sync` writes this file.\n"
        b"version: 5\narchitecture: {shared: [app]}\n"
    )
    base.write_bytes(original)
    config = project / "smelt.yml"
    previous = config.read_text(encoding="utf-8").replace(".smelt/style.yml", filename)
    config.write_text(previous, encoding="utf-8")

    assert main(["style", "sync", "--force"]) == 0
    assert main(["style", "sync", "--check"]) == 0
    assert main(["style", "sync", "--check", "--active"]) == 1
    assert base.read_bytes() == original
    assert config.read_text(encoding="utf-8") == previous


@pytest.mark.parametrize("managed", [True, False], ids=["managed", "handwritten"])
def test_retired_selector_points_to_the_owner_of_the_base(
    project: Path, capsys: pytest.CaptureFixture[str], managed: bool
) -> None:
    header = (
        "# Smelt House Style 0.37.0. `smelt style sync` writes this file.\n"
        if managed
        else ""
    )
    write_project(
        project,
        {
            ".smelt/style.yml": header
            + "version: 5\nrules: {complexity/inline-call-argument: on}\n"
        },
    )
    code, out, _ = run_cli(capsys, "check", "--format", "json")
    assert code == 2
    error = json.loads(out)["error"]["config"]
    assert error["file"] == ".smelt/style.yml"
    [issue] = error["issues"]
    assert ("smelt style sync" in issue["message"]) is managed
    assert ("smelt config migrate" in issue["message"]) is not managed


def test_managed_base_does_not_redirect_a_project_ignore_to_sync(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            ".smelt/style.yml": "# Smelt House Style 0.37.0. `smelt style sync` writes this file.\n"
            "version: 5\nrules: {complexity/inline-call-argument: on}\n",
            "smelt.yml": "version: 5\nextends: [.smelt/style.yml]\n"
            "project: {root_packages: [app]}\nignore:\n"
            "  - {rule: idioms/prefer-callable-instance, paths: [app/api.py], reason: legacy}\n",
        },
    )
    code, _, error = run_cli(capsys, "check")
    assert code == 2
    assert error.index("smelt style sync") < error.index("smelt config migrate --write")
    assert "ignore[0].rule" in error
