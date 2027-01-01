from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from smelt.cli.commands import architecture as architecture_command
from smelt.cli.file_replacement import replace_file
from smelt.config import load_config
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
            "app/__init__.py": "",
            "app/clients.py": "",
            "smelt.yml": """\
                version: 6
                project: {root_packages: [app]}
                architecture:
                  shared: [app]  # domain comment
                rules:
                  architecture/import-cycle: on  # detect cycles
                  layout/forbidden-comment: on
                  api: off
                  api/deep-reexport: on
                overrides:
                  clients:
                    match: app.clients
                    rules:
                      architecture/import-cycle: off
                      layout/forbidden-comment: off
                """,
        },
    )


def test_init_extracts_import_boundaries_without_changing_checks(project: Path) -> None:
    config = project / "smelt.yml"
    previous = load_config(config).config
    assert main(["architecture", "init"]) == 0

    target = project / ".smelt/architecture.yml"
    architecture = target.read_text(encoding="utf-8")
    root = config.read_text(encoding="utf-8")
    assert load_config(config).config.model_dump() == previous.model_dump()
    assert "# domain comment" in architecture
    assert "architecture/import-cycle: on  # detect cycles" in architecture
    assert "layout/forbidden-comment" not in architecture
    assert "api/deep-reexport" not in architecture
    assert "api/deep-reexport: on" in root
    assert "architecture/import-cycle: off" in root
    assert "architecture/import-cycle: on" not in root
    assert not (project / ".smelt/style.yml").exists()
    assert main(["architecture", "init"]) == 2
    assert target.read_text(encoding="utf-8") == architecture
    assert config.read_text(encoding="utf-8") == root


def test_init_preserves_existing_bases_and_leaves_new_checks_commented(
    project: Path,
) -> None:
    write_project(
        project,
        {
            "common.yml": "rules: {architecture/import-cycle: off}\n",
            "smelt.yml": "version: 6\nextends: common.yml\nproject: {root_packages: [app]}\n",
        },
    )
    config = project / "smelt.yml"
    before = load_config(config).config
    assert main(["architecture", "init"]) == 0
    loaded = load_config(config)
    assert loaded.config.model_dump() == before.model_dump()
    assert project / "common.yml" in loaded.inputs
    target = project / ".smelt/architecture.yml"
    assert target in loaded.inputs
    assert "#   architecture/import-cycle: on" in target.read_text(encoding="utf-8")


def test_init_leaves_concurrent_edits_intact_and_removes_its_draft(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project / "smelt.yml"
    edited = config.read_bytes() + b"# Keep my edits.\n"

    def edit_while_writing(path: Path, original: bytes, replacement: bytes) -> None:
        path.write_bytes(edited)
        replace_file(path, original, replacement)

    monkeypatch.setattr(architecture_command, "replace_file", edit_while_writing)
    code, _, error = run_cli(capsys, "architecture", "init")
    assert code == 2
    assert "changed in the meantime" in error
    assert config.read_bytes() == edited
    assert not (project / ".smelt/architecture.yml").exists()


def test_init_keeps_indented_examples_and_family_exceptions_in_the_project(
    project: Path,
) -> None:
    config = project / "smelt.yml"
    config.write_text(
        "version: 6\n"
        "project:\n"
        "  root_packages: [app]\n"
        "  # exclude:\n"
        "  #   migrations: Generated files.\n\n"
        "# Import permissions\n"
        "architecture:\n"
        "  shared: [app]\n"
        "rules:\n"
        "  api/: off\n"
        "  api/deep-reexport: on\n",
        encoding="utf-8",
    )
    assert main(["architecture", "init"]) == 0
    root = config.read_text(encoding="utf-8")
    boundaries = (project / ".smelt/architecture.yml").read_text(encoding="utf-8")
    assert "  # exclude:\n  #   migrations: Generated files." in root
    assert "api/deep-reexport: on" in root
    assert "# Import permissions" in boundaries
    assert "exclude:" not in boundaries
    assert "api/deep-reexport" not in boundaries


def test_sync_and_init_keep_settings_separate(project: Path) -> None:
    config = project / "smelt.yml"
    before = config.read_bytes()
    assert main(["style", "sync"]) == 0
    assert config.read_bytes() == before
    assert main(["style", "sync", "--check", "--active"]) == 1

    config.write_bytes(
        before.replace(
            b"version: 6", b"version: 6\nextends: [.smelt/style.yml]"
        ).replace(b"layout/forbidden-comment: on", b"")
    )
    style = project / ".smelt/style.yml"
    copy = style.read_bytes()
    assert main(["architecture", "init"]) == 0
    assert style.read_bytes() == copy
    target = project / ".smelt/architecture.yml"
    boundaries = target.read_bytes()
    original = config.read_bytes()
    style.write_bytes(copy + b"# local change\n")
    assert main(["style", "sync", "--check", "--active"]) == 1
    assert style.read_bytes() == copy + b"# local change\n"
    assert main(["style", "sync"]) == 0
    assert main(["style", "sync", "--check", "--active"]) == 0
    assert target.read_bytes() == boundaries
    assert config.read_bytes() == original
    assert style.read_bytes() == copy


def test_domain_views_filter_mixed_selectors_and_local_overrides(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, error = run_cli(capsys, "style", "show", "--format", "json")
    assert code == 0, error
    style = json.loads(out)
    code, out, error = run_cli(capsys, "architecture", "show", "--format", "json")
    assert code == 0, error
    architecture = json.loads(out)

    assert "architecture" not in style
    assert architecture["architecture"] == {"shared": ["app"]}
    assert "api" not in style["rules"]
    assert "api" not in architecture["rules"]
    assert "api/deep-reexport" not in style["rules"]
    assert architecture["rules"]["api/deep-reexport"] == "on"
    assert style["rules"]["api/prefer-facade-import"] == "off"
    assert "api/prefer-facade-import" not in architecture["rules"]
    assert style["overrides"]["clients"] == {
        "match": "app.clients",
        "rules": {"layout/forbidden-comment": "off"},
    }
    assert architecture["overrides"]["clients"] == {
        "match": "app.clients",
        "rules": {"architecture/import-cycle": "off"},
    }
    assert (project / "smelt.yml").is_file()
    assert not (project / ".smelt").exists()


def test_domain_views_resolve_broad_selectors_within_their_scope(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = project / "smelt.yml"
    config.write_text(
        "version: 6\n"
        "project: {root_packages: [app]}\n"
        "rules: {ALL: off, api/deep-reexport: on}\n"
        "overrides:\n"
        "  clients:\n"
        "    match: app.clients\n"
        "    rules: {api/: off, api/prefer-facade-import: on}\n",
        encoding="utf-8",
    )
    code, out, error = run_cli(capsys, "style", "show", "--format", "json")
    assert code == 0, error
    style = json.loads(out)
    code, out, error = run_cli(capsys, "architecture", "show", "--format", "json")
    assert code == 0, error
    architecture = json.loads(out)

    assert set(style["rules"]).isdisjoint(architecture["rules"])
    assert "ALL" not in style["rules"]
    assert architecture["rules"]["api/deep-reexport"] == "on"
    style_rules = style["overrides"]["clients"]["rules"]
    api_rules = architecture["overrides"]["clients"]["rules"]
    assert set(style_rules).isdisjoint(api_rules)
    assert style_rules["api/prefer-facade-import"] == "on"
    assert api_rules["api/deep-reexport"] == "off"


def test_init_needs_a_configured_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    assert main(["architecture", "init"]) == 2
    config = tmp_path / "smelt.yml"
    original = b"version: 5\nproject: {root_packages: [app]}\n"
    config.write_bytes(original)
    code, _, error = run_cli(capsys, "architecture", "init")
    assert code == 2
    assert "smelt config migrate --write" in error
    assert config.read_bytes() == original
    assert not (tmp_path / ".smelt").exists()
