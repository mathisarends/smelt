from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from tests.helpers import FIXTURES, write_project

if TYPE_CHECKING:
    from pathlib import Path


class TestLoading:
    def test_loads_gateway_fixture(self) -> None:
        loaded = load_config(FIXTURES / "gateway" / "smelt.yml")

        domain = loaded.config.architecture.layers["domain"]
        assert domain.third_party.default == "deny"
        assert domain.third_party.allow == ("pydantic",)
        assert loaded.root == (FIXTURES / "gateway").resolve()

    def test_version_1_points_to_the_migration(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": "version: 1\nproject: {root_packages: [app]}\n",
                "app/__init__.py": "",
            },
        )

        with pytest.raises(ConfigError, match="smelt config migrate --write") as caught:
            load_config(tmp_path / "smelt.yml")

        assert [issue.path for issue in caught.value.issues] == ["version"]
