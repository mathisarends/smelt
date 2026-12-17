from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.errors import AnalysisError
from smelt.analysis.files import FileIndex
from smelt.analysis.workspace_policy import WorkspaceIndex
from smelt.config.models import SmeltConfig
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

WORKSPACE = """
[project]
name = "root"

[tool.uv.workspace]
members = ["api", "api/plugin", "core"]
"""
CORE = '[project]\nname = "Acme_Core"\n'


def _workspace(
    root: Path, files: dict[str, str] | None = None, *, workspace: str | None = "uv"
) -> WorkspaceIndex:
    """Three members, one nested in another, without their own metadata."""
    write_project(
        root,
        {
            "pyproject.toml": WORKSPACE,
            "api/api/__init__.py": "",
            "api/plugin/plugin/__init__.py": "",
            "core/core/__init__.py": "",
            **(files or {}),
        },
    )
    config = SmeltConfig.model_validate(
        {"version": 3, "project": {"root_packages": ["core"], "workspace": workspace}}
    )
    return WorkspaceIndex(FileIndex(root, config))


class TestMembers:
    def test_lists_the_root_before_the_declared_members(self, tmp_path: Path) -> None:
        index = _workspace(tmp_path)

        assert index.members[0] == "."
        assert set(index.members[1:]) == {"api", "api/plugin", "core"}

    @pytest.mark.parametrize(
        ("path", "member"),
        [
            ("api/api/http.py", "api"),
            ("api/plugin/plugin/hook.py", "api/plugin"),
            ("apiary/x.py", "."),
            ("conftest.py", "."),
            (None, None),
        ],
    )
    def test_the_innermost_member_owns_a_path(
        self, tmp_path: Path, path: str | None, member: str | None
    ) -> None:
        assert _workspace(tmp_path).member_for_path(path) == member

    def test_a_single_project_has_no_members(self, tmp_path: Path) -> None:
        index = _workspace(tmp_path, workspace=None)

        assert (index.members, index.metadata, index.dependencies) == ((), {}, {})
        assert index.member_for_path("api/api/http.py") is None


class TestDependencies:
    @pytest.mark.parametrize(
        "declaration",
        [
            'dependencies = ["acme.core>=1"]',
            "optional-dependencies = {extra = [\"acme-core; python_version < '3'\"]}",
            'dependencies = ["acme-core"]\n[tool.uv.sources]\nacme-core = {workspace = true}',
            'dependencies = ["acme-core"]\n[tool.uv.sources]\nacme-core = {path = "../core"}',
        ],
        ids=["requirement", "extra-with-marker", "workspace-source", "path-source"],
    )
    def test_a_declared_member_is_a_dependency_under_any_spelling(
        self, tmp_path: Path, declaration: str
    ) -> None:
        index = _workspace(
            tmp_path,
            {
                "core/pyproject.toml": CORE,
                "api/pyproject.toml": f'[project]\nname = "api"\n{declaration}\n',
            },
        )

        assert index.dependencies["api"] == {"core"}

    @pytest.mark.parametrize(
        "declaration",
        [
            'dependencies = ["requests"]',
            '[dependency-groups]\ndev = ["acme-core"]',
            "[tool.uv.sources]\nacme-core = {workspace = true}",
            'dependencies = ["acme-core"]\n[tool.uv.sources]\nacme-core = {path = "../fork"}',
        ],
        ids=["external", "dev-group", "source-only", "path-outside-the-workspace"],
    )
    def test_dependencies_come_from_project_requirements_only(
        self, tmp_path: Path, declaration: str
    ) -> None:
        index = _workspace(
            tmp_path,
            {
                "core/pyproject.toml": CORE,
                "api/pyproject.toml": f'[project]\nname = "api"\n{declaration}\n',
            },
        )

        assert index.dependencies["api"] == frozenset()

    def test_members_with_dynamic_dependencies_are_unknown(
        self, tmp_path: Path
    ) -> None:
        index = _workspace(
            tmp_path,
            {
                "core/pyproject.toml": CORE,
                "api/pyproject.toml": '[project]\nname = "api"\ndynamic = ["dependencies"]\n',
            },
        )

        assert set(index.dependencies) == {".", "core"}

    @pytest.mark.parametrize(
        ("metadata", "message"),
        [
            (
                '[project]\nname = "api"\ndependencies = ["not valid!"]\n',
                r"api/pyproject\.toml: invalid dependency 'not valid!'",
            ),
            (
                '[project]\nname = "api"\ndependencies = "core"\n',
                r"project\.dependencies must be a list of requirements",
            ),
            ('[project]\nname = "acme-core"\n', "duplicate workspace project name"),
            ("[project\n", r"api/pyproject\.toml: cannot read workspace metadata"),
        ],
        ids=["requirement", "dependencies-type", "duplicate-name", "toml"],
    )
    def test_invalid_metadata_is_an_analysis_error(
        self, tmp_path: Path, metadata: str, message: str
    ) -> None:
        index = _workspace(
            tmp_path, {"core/pyproject.toml": CORE, "api/pyproject.toml": metadata}
        )

        with pytest.raises(AnalysisError, match=message):
            _ = index.dependencies
