from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import SmeltConfig


def _loaded(root: Path, policy: str) -> SmeltConfig:
    write_project(root, {"smelt.yml": policy, "app/__init__.py": ""})
    return load_config(root / "smelt.yml").config


class TestStrictYaml:
    @pytest.mark.parametrize(
        "repeated",
        [
            "architecture: {}\narchitecture: {}\n",
            "rules:\n  architecture/forbidden-layer-dependency: on\n  architecture/forbidden-layer-dependency: off\n",
            "architecture:\n  root_paths:\n    domain: domain\n    domain: other\n",
        ],
    )
    def test_duplicate_yaml_keys_are_config_errors(
        self, tmp_path: Path, repeated: str
    ) -> None:
        path = tmp_path / "smelt.yml"
        path.write_text(
            "version: 5\nproject: {root_packages: [app]}\n" + repeated, encoding="utf-8"
        )

        with pytest.raises(ConfigError, match="duplicate key") as caught:
            load_config(path)

        assert "line " in str(caught.value)

    def test_yaml_merge_can_be_overridden_explicitly(self, tmp_path: Path) -> None:
        config = _loaded(
            tmp_path,
            "version: 5\nproject: {root_packages: [app]}\n"
            "architecture:\n  layers: {domain: [], application: []}\n"
            "  root_paths:\n"
            "    <<: {domain: domain, application: other}\n"
            "    application: application\n",
        )

        assert config.architecture.layers["application"].path == "application"

    def test_rule_state_off_is_not_a_boolean(self, tmp_path: Path) -> None:
        config = _loaded(
            tmp_path,
            "version: 5\nproject: {root_packages: [app]}\n"
            "rules:\n  architecture/forbidden-layer-dependency: off\n",
        )

        assert config.rules == {"architecture/forbidden-layer-dependency": "off"}
