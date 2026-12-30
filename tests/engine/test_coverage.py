from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

import pytest

from smelt.config import load_config
from smelt.engine.check import CheckOptions
from smelt.engine.coverage import policy_hash
from tests.helpers import MEMBER_ARCHITECTURES, check, coverage_of, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = """
version: 5
project:
  root_packages: [app]
  source_roots: [app/src]
architecture:
  features: {root: app.features}
  composition_root: [app.main]
  wiring: [app.features.*.di]
  layers:
    domain: []
    application: [domain]
  feature_paths:
    domain: domain
    application: application
  third_party:
    domain: []
    application: any
  cross_feature:
    allow:
      - "application -> application"
      - {from: billing.application, to: users.domain}
  import_graph: {transitive: true, cycles: [features]}
"""


def test_unused_additive_options_preserve_released_policy_hashes(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\narchitecture: {layers: {domain: []}, root_paths: {domain: domain}}\n",
            "app/__init__.py": "",
        },
    )
    config = load_config(tmp_path / "smelt.yml").config
    legacy = config.model_dump(mode="json")
    legacy["architecture"].pop("canonical_exports")
    legacy["architecture"]["import_graph"].pop("type_checking_cycles")
    legacy["architecture"].pop("members")
    legacy["architecture"].pop("layer_access")
    legacy["architecture"]["cross_feature"].pop("dependencies")
    legacy["architecture"]["cross_feature"].pop("exposes")
    legacy["architecture"]["layers"]["domain"].pop("modules")
    legacy.pop("members")
    legacy.pop("extensions")
    legacy["project"].pop("workspace")
    expected = (
        "sha256:"
        + hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest()[:16]
    )
    assert policy_hash(config) == expected


def _project(root: Path) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": CONFIG,
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["app", "libs/*"]\n',
            "app/src/app/__init__.py": "",
            "app/src/app/main.py": "",
            "app/src/app/scripts.py": "",
            "app/src/app/features/__init__.py": "",
            "app/src/app/features/billing/__init__.py": "",
            "app/src/app/features/billing/di.py": "",
            "app/src/app/features/billing/domain/__init__.py": "",
            "app/src/app/features/billing/application/__init__.py": "",
            "app/src/app/features/users/__init__.py": "",
            "app/src/app/features/users/domain/__init__.py": "",
            "libs/tokens/src/tokens/__init__.py": "",
            "libs/docs/README.md": "",
        },
    )


class TestEffectiveCoverage:
    @pytest.mark.parametrize(
        "project_settings",
        [
            "source_roots: [other/src]",
            "source_roots: [backend/src]\n  exclude: [backend/src/app/**]",
        ],
    )
    def test_member_needs_analyzed_files_in_its_own_package(
        self, tmp_path: Path, project_settings: str
    ) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": (
                    "version: 5\nproject:\n  root_packages: [app]\n  "
                    + project_settings
                    + "\n"
                ),
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["backend"]\n',
                "backend/src/app/__init__.py": "",
                "other/src/app/__init__.py": "",
            },
        )

        coverage = coverage_of(check(tmp_path).report)

        assert coverage["omitted_workspace_members"] == [
            {
                "path": "backend",
                "reason": "no analyzed source files in: backend/src/app",
            }
        ]

    def test_namespace_member_with_analyzed_child_is_covered(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "smelt.yml": (
                    "version: 5\nproject:\n  root_packages: [app]\n"
                    "  source_roots: [backend/src]\n"
                ),
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["backend"]\n',
                "backend/src/app/inner/__init__.py": "",
            },
        )

        coverage = coverage_of(check(tmp_path).report)

        assert coverage["omitted_workspace_members"] == []

    def test_names_what_was_not_analyzed_and_what_is_exempt(
        self, tmp_path: Path
    ) -> None:
        coverage = coverage_of(check(_project(tmp_path)).report)

        assert coverage["omitted_workspace_members"] == [
            {
                "path": "libs/docs",
                "reason": "no Python package in src/ or the member directory",
            },
            {"path": "libs/tokens", "reason": "not in project.root_packages: tokens"},
        ]
        assert coverage["exempt"] == {
            "composition_root": ["app.main"],
            "wiring": ["app.features.*.di"],
        }
        assert coverage["modules"] == {
            "total": 10,
            "feature": 6,
            "shared": 0,
            "composition_root": 1,
            "unclassified": 3,
            "wiring": 1,
            "central": 0,
        }
        assert coverage["third_party"] == {"domain": [], "application": "any"}
        assert coverage["imports"] == {
            "type_checking": "include",
            "transitive": True,
            "cycles": ["features"],
            "type_checking_cycles": "include",
        }
        assert coverage["cross_feature"]["allow"] == [
            {
                "source_feature": None,
                "source_layer": "application",
                "target_feature": None,
                "target_layer": "application",
            },
            {
                "source_feature": "billing",
                "source_layer": "application",
                "target_feature": "users",
                "target_layer": "domain",
            },
        ]

    def test_policy_hash_changes_with_the_policy_only(self, tmp_path: Path) -> None:
        root = _project(tmp_path)
        before = policy_hash(load_config(root / "smelt.yml").config)
        config = root / "smelt.yml"
        config.write_text(
            "# a comment does not change the policy\n"
            + config.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        same = policy_hash(load_config(config).config)
        config.write_text(
            config.read_text(encoding="utf-8").replace(
                "transitive: true", "transitive: false"
            ),
            encoding="utf-8",
        )

        assert same == before
        assert policy_hash(load_config(config).config) != before


def test_coverage_lists_the_packages_each_member_architecture_governs(
    tmp_path: Path,
) -> None:
    write_project(tmp_path, MEMBER_ARCHITECTURES)

    coverage = coverage_of(check(tmp_path).report)

    assert coverage["member_architectures"] == {
        "packages/core": ["core"],
        "services/api": ["api"],
    }


def test_inventory_lists_test_support_apart_from_tests(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject:\n  root_packages: [app]\n  exclude:\n"
                "    - {path: tests/data/**, reason: Generated inputs.}\n"
            ),
            "app/__init__.py": "",
            "tests/__init__.py": "",
            "tests/conftest.py": "",
            "tests/test_app.py": "",
            "tests/fakes.py": "",
            "tests/data/generated.py": "",
        },
    )

    coverage = coverage_of(check(tmp_path, CheckOptions(show_coverage=True)).report)

    assert [
        entry["path"]
        for entry in coverage["inventory"]
        if entry["status"] == "test_support"
    ] == ["tests/__init__.py", "tests/fakes.py"]
    assert coverage["counts"]["test_support"] == 2
