from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import LAYERED_CONFIG, codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

FEATURE_CONFIG = """
version: 5
project:
  root_packages: [gw]
architecture:
  features:
    root: gw.features
  shared: [gw.shared]
  composition_root: [gw.bootstrap]
  layers:
    domain: []
    infrastructure: []
  feature_paths:
    domain: domain
    infrastructure: infra.adapters
"""


def _features(tmp_path: Path, files: dict[str, str]) -> Path:
    base = {
        "smelt.yml": FEATURE_CONFIG,
        "gw/__init__.py": "",
        "gw/bootstrap.py": "",
        "gw/shared/__init__.py": "",
        "gw/shared/clock.py": "",
        "gw/features/__init__.py": "",
        "gw/features/voice/__init__.py": "",
        "gw/features/voice/domain/__init__.py": "",
        "gw/features/voice/domain/call.py": "",
    }
    return write_project(tmp_path, {**base, **files})


class TestUnknownLayer:
    def test_central_bindings_cover_packages_and_their_descendants(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": """\
version: 5
project: {root_packages: [app, scripts]}
architecture:
  layers:
    tooling: []
    values: []
  root_paths:
    tooling: tooling
  layer_modules:
    tooling: [scripts]
    values: [app.error.values]
""",
                "scripts/__init__.py": "",
                "scripts/build/__init__.py": "",
                "app/__init__.py": "",
                "app/error/__init__.py": "",
                "app/error/values/__init__.py": "",
                "app/error/unknown/__init__.py": "",
            },
        )

        found = violations(root, CheckOptions(select=("architecture/unknown-layer",)))
        assert [v.source_module for v in found] == ["app.error.unknown"]

    @pytest.mark.parametrize(
        "wiring_path", ["feature.py", "assembly/__init__.py", "infra/feature.py"]
    )
    def test_declared_wiring_is_exempt_but_neighbor_is_not(
        self, tmp_path: Path, wiring_path: str
    ) -> None:
        module = (
            wiring_path.removesuffix("/__init__.py")
            .removesuffix(".py")
            .replace("/", ".")
        )
        root = _features(
            tmp_path,
            {
                "smelt.yml": FEATURE_CONFIG
                + f"  wiring: [gw.features.voice.{module}]\n",
                f"gw/features/voice/{wiring_path}": "",
                "gw/features/voice/stray.py": "",
            },
        )

        found = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

        assert [v.source_module for v in found] == ["gw.features.voice.stray"]

    def test_declared_layers_are_fine(self, tmp_path: Path) -> None:
        root = _features(
            tmp_path,
            {
                "gw/features/voice/infra/__init__.py": "",
                "gw/features/voice/infra/adapters/__init__.py": "",
                "gw/features/voice/infra/adapters/sql.py": "",
                "gw/features/voice/domain/values/__init__.py": "",
            },
        )

        assert (
            violations(root, CheckOptions(select=("architecture/unknown-layer",))) == []
        )

    def test_undeclared_package_in_feature(self, tmp_path: Path) -> None:
        root = _features(tmp_path, {"gw/features/voice/models/__init__.py": ""})

        [found] = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

        assert found.path == "gw/features/voice/models/__init__.py"
        assert found.message == (
            "voice contains package models, which is not a declared layer "
            "(domain, infrastructure)"
        )

    def test_undeclared_package_below_dotted_layer_prefix(self, tmp_path: Path) -> None:
        root = _features(
            tmp_path,
            {
                "gw/features/voice/infra/__init__.py": "",
                "gw/features/voice/infra/queues/__init__.py": "",
                "gw/features/voice/infra/queues/kafka.py": "",
            },
        )

        found = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

        assert [v.source_module for v in found] == ["gw.features.voice.infra.queues"]

    def test_namespace_package_without_init(self, tmp_path: Path) -> None:
        root = _features(tmp_path, {"gw/features/voice/misc/thing.py": ""})

        [found] = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

        assert found.path == "gw/features/voice/misc"

    def test_root_package_without_features(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": LAYERED_CONFIG,
                "app/__init__.py": "",
                "app/domain/__init__.py": "",
                "app/cli/__init__.py": "",
            },
        )

        found = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

        assert [v.source_module for v in found] == ["app.cli"]

    def test_loose_module_in_feature(self, tmp_path: Path) -> None:
        root = _features(tmp_path, {"gw/features/voice/helpers.py": ""})

        [found] = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

        assert found.path == "gw/features/voice/helpers.py"
        assert found.message == (
            "voice contains module helpers.py, which is in no layer "
            "(domain, infrastructure)"
        )
        assert found.hint == (
            "Move voice/helpers.py into a layer of voice, such as infrastructure "
            "for configuration and external services."
        )

    def test_loose_module_below_dotted_layer_prefix(self, tmp_path: Path) -> None:
        root = _features(
            tmp_path,
            {
                "gw/features/voice/infra/__init__.py": "",
                "gw/features/voice/infra/config.py": "",
                "gw/features/voice/infra/adapters/__init__.py": "",
                "gw/features/voice/infra/adapters/sql.py": "",
            },
        )

        found = violations(root, CheckOptions(select=("architecture/unknown-layer",)))

        assert [v.source_module for v in found] == ["gw.features.voice.infra.config"]

    def test_modules_outside_features_are_not_loose(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": LAYERED_CONFIG,
                "app/__init__.py": "",
                "app/main.py": "",
                "app/domain/__init__.py": "",
            },
        )

        assert (
            violations(root, CheckOptions(select=("architecture/unknown-layer",))) == []
        )


class TestUnclassifiedModule:
    def test_only_modules_outside_the_model(self, tmp_path: Path) -> None:
        root = _features(tmp_path, {"gw/settings.py": ""})

        found = violations(
            root, CheckOptions(select=("architecture/unclassified-module",))
        )

        assert codes_at(found) == [
            ("architecture/unclassified-module", "gw/settings.py", None)
        ]

    def test_skips_root_packages_outside_the_architecture(self, tmp_path: Path) -> None:
        root = _features(
            tmp_path,
            {
                "smelt.yml": FEATURE_CONFIG.replace("[gw]", "[gw, lib]"),
                "lib/__init__.py": "",
                "lib/tools.py": "",
            },
        )

        assert (
            violations(root, CheckOptions(select=("architecture/unclassified-module",)))
            == []
        )

    def test_silent_without_layers_or_features(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject:\n  root_packages: [app]\n",
                "app/__init__.py": "",
                "app/main.py": "",
            },
        )

        assert (
            violations(root, CheckOptions(select=("architecture/unclassified-module",)))
            == []
        )
