from __future__ import annotations

import hashlib
from collections.abc import MutableMapping
from typing import TYPE_CHECKING

import pytest

from smelt.analysis import AnalysisError
from smelt.analysis.files import FileIndex
from smelt.config import load_config
from smelt.config.models import SmeltConfig
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = SmeltConfig.model_validate(
    {
        "version": 5,
        "project": {"root_packages": ["app"], "exclude": ["app/generated/**"]},
    }
)


def _index(root: Path, **inventory: object) -> FileIndex:
    empty: dict[str, object] = {
        "packages": [],
        "sources": [],
        "tests": [],
        "test_support": [],
        "missing_root_packages": [],
        "yaml_paths": [],
        "forbidden_directories": [],
    }
    return FileIndex.from_inventory(root, CONFIG, empty | inventory)


def _source(module: str, path: str) -> dict[str, object]:
    return {"module": module, "path": path, "is_package": False}


def _package(module: str, path: str) -> dict[str, object]:
    return {"module": module, "path": path, "source_root": "."}


class TestDiscover:
    def test_member_budgets_select_only_member_documents(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": """
version: 5
project: {workspace: uv}
docs: {prose_budgets: {"{member}/README.md": 400}}
""",
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/core"]',
                "libs/core/src/core/__init__.py": "",
                "libs/core/README.md": "",
                "libs/other/README.md": "",
                "README.md": "",
            },
        )
        config = load_config(tmp_path / "smelt.yml").config

        assert FileIndex.discover(tmp_path, config).document_paths == (
            "libs/core/README.md",
        )

    def test_separates_sources_tests_and_shared_test_files(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "app/__init__.py": "",
                "app/service.py": "",
                "app/generated/client.py": "",
                "tests/fakes.py": "",
                "tests/test_service.py": "",
            },
        )

        index = FileIndex.discover(tmp_path, CONFIG)

        assert set(index.sources) == {"app", "app.service"}
        assert set(index.tests) == {"tests/test_service.py"}
        assert set(index.test_support) == {"tests/fakes.py"}
        assert "tests/fakes.py" in index.all_check_paths()

    def test_names_root_packages_it_cannot_find(self, tmp_path: Path) -> None:
        index = FileIndex.discover(tmp_path, CONFIG)

        assert index.missing_root_packages == ("app",)


class TestInventory:
    def test_discovered_files_are_read_only(self, tmp_path: Path) -> None:
        index = _index(tmp_path, sources=[_source("app.service", "app/service.py")])

        assert list(index.sources) == ["app.service"]
        assert not isinstance(index.sources, MutableMapping)

    def test_the_first_portion_of_a_namespace_package_names_its_path(
        self, tmp_path: Path
    ) -> None:
        index = _index(
            tmp_path,
            packages=[_package("space", "libs/a/space"), _package("space", "b/space")],
        )

        assert index.path_for_module("space") == "libs/a/space"

    def test_a_package_initializer_is_preferred_over_its_directory(
        self, tmp_path: Path
    ) -> None:
        index = _index(
            tmp_path,
            packages=[_package("app", "app")],
            sources=[_source("app", "app/__init__.py")],
        )

        assert index.path_for_module("app") == "app/__init__.py"
        assert index.path_for_module("app.missing") is None

    def test_a_planned_file_below_a_test_root_is_a_test(self, tmp_path: Path) -> None:
        index = _index(tmp_path)

        assert index.is_test_path("tests/app/test_planned.py")
        assert not index.is_test_path("tests_support/fakes.py")
        assert index.is_test_support("tests/app/fakes.py")
        assert not index.is_test_support("tests/app/test_planned.py")
        assert not index.is_test_support("tests/app/planned_test.py")
        assert not index.is_test_support("tests/app/conftest.py")

    def test_check_paths_add_yaml_files_to_the_python_ones(
        self, tmp_path: Path
    ) -> None:
        index = _index(
            tmp_path,
            sources=[_source("app.service", "app/service.py")],
            tests=[{"path": "tests/test_service.py", "test_root": "tests"}],
            yaml_paths=["compose.yaml"],
        )

        assert list(index.all_check_paths()) == [
            "app/service.py",
            "tests/test_service.py",
            "compose.yaml",
        ]


class TestReading:
    def test_a_byte_order_mark_and_windows_newlines_are_not_source(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "service.py").write_bytes(b"\xef\xbb\xbfA = 1\r\nB = 2\r\n")

        assert _index(tmp_path).read_text("service.py") == "A = 1\nB = 2\n"

    def test_an_unreadable_source_names_its_path(self, tmp_path: Path) -> None:
        with pytest.raises(AnalysisError, match=r"cannot read source app/gone\.py"):
            _index(tmp_path).read_text("app/gone.py")

    def test_a_source_edited_since_the_check_is_rejected(self, tmp_path: Path) -> None:
        source = tmp_path / "service.py"
        index = _index(tmp_path)
        index.observe({"service.py": hashlib.sha256(b"A = 1\n").hexdigest()})
        source.write_bytes(b"A = 2\n")

        with pytest.raises(AnalysisError, match="changed since the check"):
            index.read_text("service.py")

        source.write_bytes(b"A = 1\n")
        assert index.read_text("service.py") == "A = 1\n"

    @pytest.mark.parametrize(
        ("number", "expected"), [(0, ""), (1, "A = 1"), (2, "B = 2"), (3, "")]
    )
    def test_lines_count_from_one_and_are_empty_outside_the_file(
        self, tmp_path: Path, number: int, expected: str
    ) -> None:
        (tmp_path / "service.py").write_text("A = 1\nB = 2\n", encoding="utf-8")

        assert _index(tmp_path).line("service.py", number) == expected

    def test_paths_are_relative_to_the_project_even_outside_it(
        self, tmp_path: Path
    ) -> None:
        index = _index(tmp_path / "project")

        assert index.relative(tmp_path / "project/app/a.py") == "app/a.py"
        assert index.relative(tmp_path / "shared/b.py") == "../shared/b.py"
