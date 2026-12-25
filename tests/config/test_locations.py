from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import discover_config

if TYPE_CHECKING:
    from pathlib import Path


class TestDiscovery:
    @pytest.mark.parametrize("filename", ["smelt.yml", "smelt.yaml"])
    def test_walks_up_from_nested_directory(
        self, tmp_path: Path, filename: str
    ) -> None:
        (tmp_path / filename).write_text("version: 5\n")
        nested = tmp_path / "a" / "b"
        nested.mkdir(parents=True)

        assert discover_config(nested) == (tmp_path / filename).resolve()

    def test_accepts_yaml_extension(self, tmp_path: Path) -> None:
        (tmp_path / "smelt.yaml").write_text("version: 5\n")

        assert discover_config(tmp_path) == (tmp_path / "smelt.yaml").resolve()

    def test_prefers_yml_over_yaml(self, tmp_path: Path) -> None:
        (tmp_path / "smelt.yml").write_text("version: 5\n")
        (tmp_path / "smelt.yaml").write_text("version: 5\n")

        assert discover_config(tmp_path) == (tmp_path / "smelt.yml").resolve()

    def test_returns_none_without_config(self, tmp_path: Path) -> None:
        assert discover_config(tmp_path) is None
