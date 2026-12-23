from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config.discovery import (
    build_package_settings,
    child_packages,
    has_python,
    packages_in,
)
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


class TestHasPython:
    @pytest.mark.parametrize(
        ("file", "directory", "expected"),
        [
            ("app/nested/a.py", "app", True),
            ("app/README.md", "app", False),
            ("my-app/a.py", "my-app", False),
            ("tests/test_a.py", "tests", False),
            ("app/a.py", "missing", False),
        ],
        ids=["nested", "no-python", "not-importable", "ignored", "missing"],
    )
    def test_a_package_directory_is_importable_and_holds_python(
        self, tmp_path: Path, file: str, directory: str, *, expected: bool
    ) -> None:
        write_project(tmp_path, {file: ""})

        assert has_python(tmp_path / directory) is expected


class TestChildPackages:
    def test_lists_packages_by_name_without_tooling_directories(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {"web/a.py": "", "app/a.py": "", "docs/conf.py": "", "setup.py": ""},
        )

        assert [p.name for p in child_packages(tmp_path)] == ["app", "web"]

    def test_a_missing_directory_has_no_packages(self, tmp_path: Path) -> None:
        assert child_packages(tmp_path / "src") == []


class TestPackagesIn:
    def test_namespace_packages_need_a_source_root_or_a_flag(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {"src/space/inner/__init__.py": "", "flat/space/inner/__init__.py": ""},
        )

        assert packages_in(tmp_path / "src") == [tmp_path / "src/space"]
        assert packages_in(tmp_path / "flat") == []
        assert packages_in(tmp_path / "flat", namespace=True) == [
            tmp_path / "flat/space"
        ]

    @pytest.mark.parametrize(
        ("declared", "expected"),
        [("app", ["app"]), ("renamed", ["app", "deploy"])],
        ids=["present", "missing"],
    )
    def test_declared_modules_select_the_packages_when_one_exists(
        self, tmp_path: Path, declared: str, expected: list[str]
    ) -> None:
        write_project(
            tmp_path,
            {
                "pyproject.toml": f'[tool.uv.build-backend]\nmodule-name = "{declared}"\n',
                "app/__init__.py": "",
                "deploy/__init__.py": "",
            },
        )

        assert [p.name for p in packages_in(tmp_path)] == expected


class TestBuildPackageSettings:
    @pytest.mark.parametrize(
        ("backend", "expected"),
        [
            ('module-name = "space.inner"', ({"space"}, False)),
            ('module-name = ["a.b", "c"]\nnamespace = true', ({"a", "c"}, True)),
            ("module-name = 3", (set(), False)),
        ],
        ids=["dotted", "several", "invalid"],
    )
    def test_reads_the_top_level_modules_of_the_uv_backend(
        self, tmp_path: Path, backend: str, expected: tuple[set[str], bool]
    ) -> None:
        write_project(
            tmp_path, {"pyproject.toml": f"[tool.uv.build-backend]\n{backend}\n"}
        )

        assert build_package_settings(tmp_path) == expected

    def test_unreadable_metadata_declares_nothing(self, tmp_path: Path) -> None:
        write_project(tmp_path, {"broken/pyproject.toml": "[tool\n"})

        assert build_package_settings(tmp_path / "broken") == (set(), False)
        assert build_package_settings(tmp_path / "missing") == (set(), False)
