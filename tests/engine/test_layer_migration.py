from __future__ import annotations

import pytest
import yaml

from smelt.config.errors import ConfigError
from smelt.engine.layer_migration import LayerModuleMigration

LEGACY = """\
architecture:
  modules:
    app.cli: adapters  # command entry points
    app.http: adapters
  layers:
    adapters:
      path: adapters
      modules: [app.http]
"""


def _migrate(text: str, *, final: bool = True) -> tuple[str, tuple[str, ...]]:
    migration = LayerModuleMigration().migrate(text, yaml.safe_load(text), final=final)
    return migration.text, migration.notes


class TestLayerModuleMigration:
    def test_legacy_modules_join_their_layer_with_their_comments(self) -> None:
        text, notes = _migrate(LEGACY)

        assert "# command entry points" in text
        assert yaml.safe_load(text)["architecture"] == {
            "layers": {
                "adapters": {"path": "adapters", "modules": ["app.http", "app.cli"]}
            }
        }
        assert notes == ("Moved architecture.modules to layer modules lists.",)

    def test_a_file_without_legacy_modules_is_unchanged(self) -> None:
        text = "architecture:\n  layers: {domain: {path: domain}}\n"

        assert _migrate(text) == (text, ())

    def test_the_last_file_must_declare_each_layer(self) -> None:
        text = (
            "architecture:\n  modules: {app.http: adaptres}\n  layers: {adapters: {}}\n"
        )

        with pytest.raises(ConfigError, match='unknown layer "adaptres"'):
            _migrate(text)

    def test_a_base_may_leave_a_layer_to_a_derived_file(self) -> None:
        text = "architecture:\n  modules: {app.http: api}\n  layers: {}\n"

        migrated, _ = _migrate(text, final=False)

        assert yaml.safe_load(migrated)["architecture"] == {"layers": {}}

    def test_a_derived_list_replacing_the_base_list_keeps_legacy_modules(
        self,
    ) -> None:
        migration = LayerModuleMigration()
        base = "architecture:\n  modules: {app.http: api}\n  layers: {api: {}}\n"
        derived = "architecture:\n  layers:\n    api: {modules: [app.jobs]}\n"
        effective = {
            "architecture": {
                "modules": {"app.http": "api"},
                "layers": {"api": {"modules": ["app.jobs"]}},
            }
        }
        migration.migrate(base, yaml.safe_load(base), final=False)

        migrated = migration.migrate(derived, effective, final=True)

        assert yaml.safe_load(migrated.text)["architecture"]["layers"] == {
            "api": {"modules": ["app.jobs", "app.http"]}
        }
