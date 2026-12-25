from __future__ import annotations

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
            "pyproject.toml": """\
                [project]
                name = "example"

                [tool.ruff]
                extend = ".smelt/ruff.toml"
                line-length = 100
                """,
            "smelt.yml": """\
                version: 5
                extends: [.smelt/base.yml]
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
    assert ".smelt/base.yml  missing" in out
    assert ".smelt/ruff.toml  missing" in out
    assert "smelt policy sync" in out
    assert not (project / ".smelt").exists()

    assert main(["policy", "sync"]) == 0
    assert not (project / "smelt.base.yml").exists()
    assert not (project / "ruff.base.toml").exists()
    for path, original in configs.items():
        assert path.read_bytes() == original
    smelt = project / ".smelt/base.yml"
    ruff = project / ".smelt/ruff.toml"
    assert f"# Smelt Policy {__version__}" in smelt.read_text(encoding="utf-8")
    assert "typing/prefer-type-statement: on" in smelt.read_text(encoding="utf-8")
    assert 'required-version = ">=0.16.0"' in ruff.read_text(encoding="utf-8")
    smelt.write_text(
        smelt.read_text(encoding="utf-8"), encoding="utf-8", newline="\r\n"
    )
    before = smelt.stat().st_mtime_ns
    assert main(["policy", "check"]) == 0
    assert main(["policy", "sync"]) == 0
    assert smelt.stat().st_mtime_ns == before
    assert b"\r\n" in smelt.read_bytes()


@pytest.mark.parametrize(
    "command", [("policy", "check"), ("verify",)], ids=["policy-check", "verify"]
)
def test_managed_skill_version_must_match(
    project: Path, capsys: pytest.CaptureFixture[str], command: tuple[str, ...]
) -> None:
    assert main(["policy", "sync"]) == 0
    assert main(["skill", "install"]) == 0
    assert main(list(command)) == 0
    capsys.readouterr()
    marker = project / ".agents/skills/smelt/VERSION"
    marker.write_text("0.34.0\n", encoding="utf-8")
    code, out, err = run_cli(capsys, *command)
    assert code == 1, (out, err)
    assert ".agents/skills/smelt/VERSION" in out
    assert "0.34.0" in out
    assert "smelt skill install --force" in out
    assert "smelt policy sync" not in out
    assert marker.read_text(encoding="utf-8") == "0.34.0\n"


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
    assert "extends .smelt/ruff.toml" in out
    assert 'style.imports = "absolute"' in out
    assert "line-length = 100" in out
    assert "typing/prefer-type-statement" not in out
    assert "example" not in out


def test_sync_and_show_explain_ruff_replacement_but_check_only_compares_copies(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "ruff.toml").write_text(
        """\
extend = ".smelt/ruff.toml"
# The select = setting below replaces the shared list.
[lint]
select = ["F", "FBT", "ANN", "T20"]
extend-select = ["ANN", "PT"]
""",
        encoding="utf-8",
    )

    for action in ("sync", "show"):
        code, out, err = run_cli(capsys, "policy", action)
        assert code == 0, (out, err)
        assert "ruff.toml:4" in out
        assert 'extend-select = ["ANN", "PT", "T20"]' in out

    code, out, err = run_cli(capsys, "policy", "check")
    assert code == 0, (out, err)
    assert "extend-select" not in out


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
        architecture:
          layers:
            web: {modules: [app]}
            data: {modules: [app.data], third_party: allow}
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
    assert "web inherits default_third_party: deny from .smelt/base.yml" in out
    assert "data inherits" not in out
    assert 'tests/unbounded-wait = "on"  (drops polling_loops: true)' in out
    assert "drops exception_loops" not in out
    assert '{extend: ["Api"]}' in out
    assert out.count("{extend:") == 1
    assert (project / "smelt.yml").read_bytes() == before


def test_show_marks_only_covered_ruff_settings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "ruff.toml": """\
        extend = ".smelt/ruff.toml"
        line-length = 88
        [lint]
        extend-select = ["E", "B006", "T20"]
        [lint.extend-per-file-ignores]
        "tests/**/test_*.py" = ["FBT001", "ASYNC110"]
        "other/*.py" = ["FBT001"]
        """
        },
    )
    assert main(["policy", "sync"]) == 0
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert "line-length = 88  (redundant)" in out
    assert '["E", "B006", "T20"]  (redundant: E, B006)' in out
    assert 'tests/**/test_*.py = ["FBT001", "ASYNC110"]  (redundant)' in out
    assert 'other/*.py = ["FBT001"]  (redundant)' not in out


def test_show_keeps_ruff_replacements_and_reenabled_selectors(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "ruff.toml": """\
        extend = ".smelt/ruff.toml"
        [lint]
        ignore = ["E"]
        extend-select = ["E501"]
        [lint.per-file-ignores]
        "other/*.py" = ["E501"]
        [lint.extend-per-file-ignores]
        "tests/**/test_*.py" = ["FBT001", "ASYNC110"]
        """
        },
    )
    assert main(["policy", "sync"]) == 0
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert "redundant" not in out


def test_show_explains_member_defaults_and_missing_ruff_source_roots(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        project,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]\n',
            "ruff.toml": 'extend = ".smelt/ruff.toml"\n',
            "smelt.yml": "version: 5\nextends: [.smelt/base.yml]\nproject: {workspace: uv}\n",
            "libs/shop/pyproject.toml": '[project]\nname = "shop"\n',
            "libs/shop/src/shop/__init__.py": "",
            "libs/shop/smelt.yml": """\
            architecture:
              default_third_party: deny
              layers:
                domain: {modules: [shop]}
            """,
            "libs/billing/src/billing/__init__.py": "",
            "libs/billing/pyproject.toml": '[project]\nname = "billing"\n',
            "libs/billing/smelt.yml": "architecture: {layers: {web: {modules: [billing]}}}\n",
        },
    )
    assert main(["policy", "sync"]) == 0
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert 'architecture.default_third_party = "deny"  (redundant)' in out
    assert "web inherits default_third_party: deny from .smelt/base.yml" in out
    assert "libs/shop/src" in out
    assert "libs/billing/src" in out
    write_project(
        project, {"ruff.toml": 'extend = ".smelt/ruff.toml"\nsrc = ["libs/*/src"]\n'}
    )
    code, out, err = run_cli(capsys, "policy", "show")
    assert code == 0, err
    assert "libs/shop/src" not in out
    assert "libs/billing/src" not in out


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

                [tool.ruff]
                extend = ".smelt/ruff.toml"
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
    ruff = project / ".smelt/ruff.toml"
    original = smelt.read_text(encoding="utf-8")
    old = original.replace(__version__, "0.1.0", 1)
    smelt.write_text(old, encoding="utf-8")
    ruff.write_bytes(ruff.read_bytes() + b"# local\n")

    code, out, _ = run_cli(capsys, "policy", "check")

    assert code == 1
    assert "out of date (0.1.0)" in out
    assert ".smelt/ruff.toml  modified" in out
    assert smelt.read_text(encoding="utf-8") == old
    assert ruff.read_bytes().endswith(b"# local\n")
    assert main(["policy", "sync"]) == 0
    assert smelt.read_text(encoding="utf-8") == original
    assert main(["policy", "check"]) == 0


def test_sync_preserves_an_existing_unmanaged_file_until_explicitly_replaced(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    local = project / ".smelt/ruff.toml"
    local.parent.mkdir()
    local.write_bytes(b"line-length = 98\n")

    code, _, err = run_cli(capsys, "policy", "sync")

    assert code == 2
    assert "--force" in err
    assert local.read_bytes() == b"line-length = 98\n"
    assert not (project / ".smelt/base.yml").exists()
    assert main(["policy", "sync", "--force"]) == 0
    assert main(["policy", "check"]) == 0


def test_explicit_config_syncs_beside_the_config_from_another_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project / "app")
    assert main(["policy", "sync", "--config", "../smelt.yml"]) == 0
    assert main(["--config", "../smelt.yml", "policy", "check"]) == 0
    assert (project / ".smelt/ruff.toml").is_file()
    assert not (project / "app/.smelt/ruff.toml").exists()


def test_workspace_member_uses_the_root_copies(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_project(
        project,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["members/*"]\n',
            "smelt.yml": "version: 5\nproject: {workspace: uv}\n",
            "members/app/pyproject.toml": '[project]\nname = "app"\n',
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
    assert (directory / "ruff.toml").is_file()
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


def test_sync_explains_how_to_retire_house_policy_copies(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = project / "smelt.base.yml"
    header = "# House Policy 0.34.0. `house-policy sync` writes this file.\n"
    old.write_text(header + "# Deviations belong in smelt.yml.\n", encoding="utf-8")
    code, _, err = run_cli(capsys, "policy", "sync")
    assert code == 2
    assert "smelt.base.yml" in err
    assert "ruff.base.toml" in err
    assert "smelt policy sync" in err
    assert old.read_text(encoding="utf-8").startswith(header)
    old.rename(project / "smelt.base.yml.bak")
    assert main(["policy", "sync"]) == 0
    assert (project / ".smelt/base.yml").is_file()
