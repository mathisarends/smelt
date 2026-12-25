from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from smelt.config.workspace import member_directories
from tests.config.conftest import PYPROJECT, ROOT, workspace
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


def test_roots_apply_inside_every_declared_member(tmp_path: Path) -> None:
    project = load_config(workspace(tmp_path) / "smelt.yml").config.project

    assert project.source_roots == ("packages/core/src", "services/api/src")
    assert project.test_roots == ("tests", "services/api/tests")
    assert project.root_packages == ("core", "api")


@pytest.mark.parametrize("pattern", ["", "../outside", "/absolute", "C:\\absolute"])
def test_member_boundary_globs_stay_inside_theworkspace(
    tmp_path: Path, pattern: str
) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": ROOT
            + f"architecture:\n  members:\n    '{pattern}': {{may_depend_on: []}}\n"
        },
    )

    with pytest.raises(ConfigError, match="workspace-relative"):
        load_config(root / "smelt.yml")


def test_member_boundaries_require_a_uvworkspace(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\narchitecture: {members: {'packages/*': {may_depend_on: []}}}\n",
            "app/__init__.py": "",
        },
    )

    with pytest.raises(ConfigError, match=r"requires project\.workspace: uv"):
        load_config(root / "smelt.yml")


def test_a_root_project_contributes_its_packages_but_not_member_folders(
    tmp_path: Path,
) -> None:
    root = workspace(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "gateway"\n' + PYPROJECT,
            "smelt.yml": "version: 5\nproject: {workspace: uv}\n",
            "gateway/__init__.py": "",
        },
    )

    project = load_config(root / "smelt.yml").config.project

    assert project.root_packages == ("gateway", "core", "api")


def test_regular_member_package_shadows_workspace_namespace_scaffolding(
    tmp_path: Path,
) -> None:
    root = workspace(
        tmp_path,
        {
            "pyproject.toml": '[project]\nname = "gateway"\n' + PYPROJECT,
            "smelt.yml": "version: 5\nproject: {workspace: uv, source_roots: ['.'], root_packages: [packages]}\n",
            "services/api/packages/__init__.py": "",
        },
    )

    config = load_config(root / "smelt.yml").config

    assert config.workspace_packages[""] == ()
    assert config.workspace_packages["services/api"] == ("packages",)


def test_member_directories_report_why_a_member_is_skipped(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "pyproject.toml": PYPROJECT.replace(
                '"packages/*"', '"packages/*", "tools/*"'
            )
        },
    )

    assert [(m.path, m.skipped) for m in member_directories(root)] == [
        ("packages/core", None),
        ("packages/legacy", "excluded by tool.uv.workspace.exclude"),
        ("services/api", None),
        ("tools/*", "matches no directory"),
    ]


@pytest.mark.parametrize("reason", ["''", "'   '"])
def test_member_style_rejects_blank_reasons(tmp_path: Path, reason: str) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": ROOT + "style: {dataclass_options: [slots]}\n",
            "packages/core/smelt.yml": (
                "style:\n  dataclass_options: []\n"
                f"  reasons: {{dataclass_options: {reason}}}\n"
            ),
        },
    )

    with pytest.raises(ConfigError) as caught:
        load_config(root / "smelt.yml")

    assert caught.value.issues[0].path == "style.reasons.dataclass_options"


@pytest.mark.parametrize(
    ("member", "location", "message"),
    [
        ("extends: ../../base.yml\n", "extends", "inherits the workspace root"),
        (
            "architecture: {shared: [core.shared]}\n",
            "architecture.shared[0]",
            "not inside this member's packages",
        ),
        (
            "architecture: {import_graph: {transitive: true}}\n",
            "architecture.import_graph",
            "set once in the workspace root",
        ),
        (
            "architecture: {members: {}}\n",
            "architecture.members",
            "set once in the workspace root",
        ),
        ("project: {source_roots: [lib]}\n", "project.source_roots", "only add"),
        ("debt: ../debt.json\n", "debt", "member-relative"),
        ("rules: {Nope: on}\n", "rules", "not a rule name"),
        (
            "architecture:\n  packages:\n    x: {match: core, public: ['.']}\n",
            "architecture.packages.x.match",
            "outside this member",
        ),
    ],
)
def test_member_errors_name_the_member_file_and_its_own_key(
    tmp_path: Path, member: str, location: str, message: str
) -> None:
    root = workspace(tmp_path, {"services/api/smelt.yml": member})

    with pytest.raises(ConfigError, match=message) as caught:
        load_config(root / "smelt.yml")

    issue = caught.value.issues[0]
    assert issue.path == location
    assert (issue.source or caught.value.source or "").endswith(
        "services/api/smelt.yml"
    )


def test_package_names_must_be_unique_across_members(tmp_path: Path) -> None:
    root = workspace(tmp_path, {"packages/core/src/api/__init__.py": ""})

    with pytest.raises(ConfigError, match='package "api" exists in workspace members'):
        load_config(root / "smelt.yml")


def test_empty_member_architecture_has_no_layout(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "packages/core/smelt.yml": "architecture: {}\n",
        },
    )

    config = load_config(root / "smelt.yml").config

    assert config.members["packages/core"].architecture is None
    assert not config.architecture.has_layout


def test_member_package_api_has_no_local_layers(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "packages/core/smelt.yml": """
                architecture:
                  packages:
                    public-api: {match: core, public: ['.']}
                overrides:
                  public-api: {match: core, rules: {complexity/excess-positional-parameters: {max: 2}}}
                """,
        },
    )

    loaded = load_config(root / "smelt.yml").config

    assert not loaded.members["packages/core"].governs_architecture
    contract = loaded.structure.contracts["packages/core:public-api"]
    assert contract.public == (".",)
    assert contract.max_positional_parameters == 2
    assert not loaded.architecture.has_layout


def test_root_architecture_error_names_the_governing_member(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": ROOT + "architecture: {shared: [core]}\n",
            "packages/core/smelt.yaml": "architecture: {shared: [core.ids]}\n",
        },
    )

    with pytest.raises(ConfigError, match=r"workspace member.*packages/core") as caught:
        load_config(root / "smelt.yml")

    assert caught.value.issues[0].path == "architecture.shared[0]"


def test_loading_a_member_config_selects_the_workspace_root(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {"services/api/smelt.yml": "rules: {complexity/duplicate-function: on}\n"},
    )

    loaded = load_config(root / "services/api/smelt.yml")

    assert loaded.path == (root / "smelt.yml").resolve()
    assert loaded.member == "services/api"
    assert loaded.config.members["services/api"].rules == {
        "complexity/duplicate-function": "on"
    }
    assert loaded.inputs[-1] == (root / "services/api/smelt.yml").resolve()


def test_without_a_workspace_root_a_nested_config_stays_its_own_project(
    tmp_path: Path,
) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [api]}\n",
            "services/api/smelt.yml": "version: 5\nproject: {source_roots: [src]}\n",
        },
    )

    loaded = load_config(root / "services/api/smelt.yml")

    assert loaded.member is None
    assert loaded.root == (root / "services/api").resolve()
    assert loaded.config.members == {}


def test_the_root_cannot_declare_members_inline(tmp_path: Path) -> None:
    root = workspace(
        tmp_path, {"smelt.yml": ROOT + "members: {services/api: {rules: {ALL: on}}}\n"}
    )

    with pytest.raises(ConfigError, match="each workspace member keeps its own"):
        load_config(root / "smelt.yml")


@pytest.mark.parametrize("path", ["services/api/src/api", "tools/example"])
def test_misplaced_workspace_config_reports_a_diagnostic_and_loads_root(
    tmp_path: Path, path: str
) -> None:
    misplaced = f"{path}/smelt.yaml"
    root = workspace(tmp_path, {misplaced: "rules: [this file is ignored]\n"})

    loaded = load_config(root / misplaced)

    assert loaded.root == root.resolve()
    [diagnostic] = loaded.diagnostics
    assert diagnostic.source == misplaced
    assert "ignored config" in diagnostic.message


def test_member_without_workspace_opt_in_explains_root_setting(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [api]}\n",
            "services/api/smelt.yml": "rules: {complexity/excess-positional-parameters: {state: on, max: 2}}\n",
        },
    )

    with pytest.raises(ConfigError, match=r"project\.workspace: uv"):
        load_config(root / "services/api/smelt.yml")
