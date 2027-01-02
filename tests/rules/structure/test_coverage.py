from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis import AnalysisError
from smelt.config import ConfigError
from smelt.diagnostics.render.text import render_text
from smelt.engine.check import CheckOptions
from tests.helpers import check, coverage_of, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = """
version: 5
project:
  root_packages: [app]
  source_roots: [src]
rules:
  architecture/uncovered-source: on
architecture:
  layers:
    domain: []
  root_paths:
    domain: domain
"""
_UNLAYERED = {
    "smelt.yml": "version: 5\nproject: {root_packages: [app], source_roots: [src]}\n"
    "rules: {architecture/uncovered-source: on}\n",
    "src/app/__init__.py": "",
    "src/app/service.py": "VALUE = 1\n",
}


def _project(root: Path, files: dict[str, str]) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": CONFIG,
            "src/app/__init__.py": "",
            "src/app/domain/model.py": "VALUE = 1\n",
            **files,
        },
    )


class TestStrictCoverage:
    def test_loose_script_gets_a_valid_package_placement_hint(
        self, tmp_path: Path
    ) -> None:
        root = _project(tmp_path, {"src/runner.py": "VALUE = 1\n"})

        [found] = violations(root)

        assert found.code == "architecture/uncovered-source"
        assert found.hint is not None
        assert "standalone module into a governed package" in found.hint
        assert found.expected is not None
        assert found.expected["root_package"] is None

    def test_flat_library_with_no_workspace_or_ddd_layout(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject: {root_packages: [arithmetic]}\narchitecture:\n  shared: [arithmetic]\nrules: {architecture/uncovered-source: on}\n",
                "arithmetic/__init__.py": "from arithmetic.operations import add\n",
                "arithmetic/operations.py": "def add(left, right):\n    return left + right\n",
                "tests/test_operations.py": "def test_add(): pass\n",
            },
        )

        outcome = check(root, CheckOptions(show_coverage=True))

        assert not outcome.report.failed
        assert coverage_of(outcome.report)["complete"]
        assert {
            entry["status"] for entry in coverage_of(outcome.report)["inventory"]
        } == {"governed"}

    def test_custom_layers_and_source_roots_do_not_depend_on_uv(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": """
                version: 5
                project:
                  root_packages: [corelib, persistence]
                  source_roots: [python/core, extensions]
                rules:
                  architecture/uncovered-source: on
                architecture:
                  layers:
                    pure: []
                    connectors: [pure]
                  root_paths:
                    pure: logic
                    connectors: drivers
                  layer_modules:
                    connectors: [persistence]
            """,
                "python/core/corelib/__init__.py": "",
                "python/core/corelib/logic/calculate.py": "VALUE = 1\n",
                "extensions/persistence/__init__.py": "",
                "extensions/persistence/adapter.py": "from corelib.logic.calculate import VALUE\n",
            },
        )

        outcome = check(root, CheckOptions(show_coverage=True))

        assert not outcome.report.failed
        assert coverage_of(outcome.report)["complete"]
        entries = {
            entry["module"]: entry for entry in coverage_of(outcome.report)["inventory"]
        }
        assert entries["corelib.logic.calculate"]["layer"] == "pure"
        assert entries["persistence.adapter"]["layer"] == "connectors"
        assert entries["persistence.adapter"]["source_root"] == "extensions"

    @pytest.mark.parametrize(
        "metadata", ["[invalid", '[tool.uv.workspace]\nmembers = "libs/*"\n']
    )
    def test_strict_discovery_does_not_hide_invalid_workspace_metadata(
        self, tmp_path: Path, metadata: str
    ) -> None:
        root = _project(tmp_path, {"pyproject.toml": metadata})

        with pytest.raises(AnalysisError, match=r"pyproject\.toml"):
            check(root)

    def test_configured_mode_marks_unknown_workspace_coverage_incomplete(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    "  architecture/uncovered-source: on",
                    "  architecture/uncovered-source: off",
                ),
                "pyproject.toml": "[invalid",
            },
        )

        outcome = check(root)

        assert not outcome.report.failed
        assert not coverage_of(outcome.report)["complete"]
        assert coverage_of(outcome.report)["discovery_errors"]

    def test_feature_only_architecture_does_not_need_invented_layers(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 5\nproject: {root_packages: [app], source_roots: [src]}\narchitecture:\n  features: {root: app.features}\nrules: {architecture/uncovered-source: on}\n",
                "src/app/__init__.py": "",
                "src/app/features/one/model.py": "VALUE = 1\n",
                "src/app/features/two/model.py": "VALUE = 2\n",
            },
        )

        assert violations(root) == []

    def test_deep_namespace_workspace_uses_the_src_import_root(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/client"]\n',
                "libs/client/src/client/models/value.py": "VALUE = 1\n",
            },
        )

        [found] = violations(root)

        assert found.source_module == "client.models.value"
        assert found.expected is not None
        assert found.expected["source_root"] == "libs/client/src"

    def test_text_groups_one_missing_package_and_json_keeps_each_path(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path, {"src/client/first.py": "", "src/client/second.py": ""}
        )
        outcome = check(root)

        text = render_text(outcome.report, lambda path, line: "")

        assert len(outcome.report.violations) == 2
        assert text.count("architecture/uncovered-source") == 1
        assert "2 source files have incomplete policy coverage" in text

    @pytest.mark.parametrize(
        "initializer",
        [
            '__version__: str = "1"\n',
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app.domain.model import VALUE\n",
        ],
    )
    def test_typed_and_guarded_metadata_are_facades(
        self, tmp_path: Path, initializer: str
    ) -> None:
        root = _project(tmp_path, {"src/app/__init__.py": initializer})

        assert violations(root) == []

    def test_package_version_lookup_is_metadata_not_implementation(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "src/app/__init__.py": 'from importlib.metadata import version as package_version, PackageNotFoundError\ntry:\n    __version__ = package_version("example")\nexcept PackageNotFoundError:\n    __version__ = "0.0.0"\n'
            },
        )

        assert violations(root) == []

    def test_unselected_package_is_not_a_clean_check(self, tmp_path: Path) -> None:
        root = _project(tmp_path, {"src/client/api.py": "VALUE = 1\n"})

        [found] = violations(root)

        assert (found.code, found.path, found.source_module) == (
            "architecture/uncovered-source",
            "src/client/api.py",
            "client.api",
        )

    @pytest.mark.parametrize("exclude_uv_member", [False, True])
    def test_omitted_python_workspace_members_are_inventoried(
        self, tmp_path: Path, exclude_uv_member: bool
    ) -> None:
        workspace = '[tool.uv.workspace]\nmembers = ["libs/client", "docs"]\n'
        if exclude_uv_member:
            workspace += 'exclude = ["libs/client"]\n'
        root = _project(
            tmp_path,
            {
                "pyproject.toml": workspace,
                "libs/client/src/client/api.py": "VALUE = 1\n",
                "docs/README.md": "Documentation\n",
            },
        )

        [found] = violations(root)

        assert found.code == "architecture/uncovered-source"
        assert found.path == "libs/client/src/client/api.py"
        assert found.source_module == "client.api"

    def test_reasoned_exclusion_explains_an_omitted_member(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    "  source_roots: [src]",
                    '  source_roots: [src]\n  exclude: [{path: "libs/client/**", reason: "Generated SDK, validated by its generator"}]',
                ),
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/client"]\n',
                "libs/client/src/client/api.py": "VALUE = 1\n",
            },
        )

        outcome = check(root, CheckOptions(show_coverage=True))

        assert not outcome.report.failed
        assert coverage_of(outcome.report)["complete"] is True
        entry = next(
            item
            for item in coverage_of(outcome.report)["inventory"]
            if item["path"] == "libs/client/src/client/api.py"
        )
        assert entry["status"] == "excluded"
        assert entry["reason"] == "Generated SDK, validated by its generator"

    def test_legacy_exclusions_need_a_reason_in_strict_mode(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    "  source_roots: [src]",
                    "  source_roots: [src]\n  exclude: ['src/client/**']",
                ),
                "src/client/api.py": "",
            },
        )

        [found] = violations(root)

        assert found.code == "architecture/uncovered-source"
        assert "no coverage reason" in found.message

    def test_configured_mode_reports_gaps_without_changing_exit_behavior(
        self, tmp_path: Path
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    "  architecture/uncovered-source: on",
                    "  architecture/uncovered-source: off",
                ),
                "src/client/api.py": "",
            },
        )

        outcome = check(root)

        assert not outcome.report.failed
        assert coverage_of(outcome.report)["complete"] is False
        assert "inventory" not in coverage_of(outcome.report)
        assert coverage_of(outcome.report)["counts"]["uncovered"] == 1

    def test_entire_unclassified_library_cannot_escape(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace("[app]", "[app, client]"),
                "src/client/api.py": "VALUE = 1\n",
            },
        )

        [found] = violations(root)

        assert found.code == "architecture/uncovered-source"
        assert "unclassified" in found.message

    @pytest.mark.parametrize(
        "initializer",
        [
            "",
            '__version__ = "1"\n',
            '"""Public exports."""\nfrom app.domain.model import VALUE\n__all__ = ["VALUE"]\n',
        ],
    )
    def test_package_metadata_and_facades_do_not_need_fake_layers(
        self, tmp_path: Path, initializer: str
    ) -> None:
        root = _project(tmp_path, {"src/app/__init__.py": initializer})

        outcome = check(root, CheckOptions(show_coverage=True))

        assert not outcome.report.failed
        assert coverage_of(outcome.report)["complete"] is True
        facade = next(
            item
            for item in coverage_of(outcome.report)["inventory"]
            if item["path"] == "src/app/__init__.py"
        )
        assert facade["status"] == "facade"

    @pytest.mark.parametrize(
        "initializer",
        ["def make_service(): pass\n", "class Service: pass\n", "__all__ = list()\n"],
    )
    def test_implementation_in_an_initializer_is_not_a_pure_facade(
        self, tmp_path: Path, initializer: str
    ) -> None:
        root = _project(tmp_path, {"src/app/__init__.py": initializer})

        [found] = violations(root)

        assert found.code == "architecture/uncovered-source"
        assert found.path == "src/app/__init__.py"

    def test_known_library_policy_and_tests_are_not_gaps(self, tmp_path: Path) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace("[app]", "[app, client]")
                + "  layer_modules: {domain: [client]}\n",
                "src/client/api.py": "VALUE = 1\n",
                "tests/helpers.py": "VALUE = 1\n",
                "tests/test_system.py": "def test_behavior(): pass\n",
            },
        )

        outcome = check(root, CheckOptions(show_coverage=True))

        assert not outcome.report.failed
        entry = next(
            item
            for item in coverage_of(outcome.report)["inventory"]
            if item["path"] == "src/client/api.py"
        )
        assert entry["status"] == "governed"
        assert "architecture.layer_modules.domain" in entry["policies"]
        tests = {
            item["path"]: item["status"]
            for item in coverage_of(outcome.report)["inventory"]
            if item["path"].startswith("tests/")
        }
        assert tests == {"tests/helpers.py": "test_support"}

    def test_scoping_and_rule_selection_cannot_hide_gaps(self, tmp_path: Path) -> None:
        root = _project(tmp_path, {"src/client/api.py": ""})

        [found] = violations(
            root,
            CheckOptions(
                paths=("src/app/domain/model.py",),
                select=("architecture/forbidden-layer-dependency",),
            ),
        )

        assert (found.code, found.path) == (
            "architecture/uncovered-source",
            "src/client/api.py",
        )

    def test_baseline_and_suppressions_cannot_accept_coverage_gaps(
        self, tmp_path: Path
    ) -> None:
        config = (
            CONFIG.replace("[app]", "[app, client]")
            + "ignore:\n  - rule: architecture/uncovered-source\n    paths: ['src/**']\n    reason: intentionally ignored\n"
        )
        root = _project(
            tmp_path,
            {
                "smelt.yml": config,
                "src/client/api.py": "# smelt: ignore-file[architecture/uncovered-source] -- legacy\nVALUE = 1\n",
            },
        )
        outcome = check(root)

        assert outcome.report.failed
        codes = [v.code for v in outcome.report.violations]
        assert "architecture/uncovered-source" in codes

    def test_project_without_layers_needs_none(self, tmp_path: Path) -> None:
        root = write_project(tmp_path, _UNLAYERED)

        outcome = check(root, CheckOptions(show_coverage=True))

        assert not outcome.report.failed
        coverage = coverage_of(outcome.report)
        assert coverage["complete"]
        listed = {entry["path"]: entry for entry in coverage["inventory"]}
        assert listed["src/app/service.py"]["status"] == "unclassified"
        assert "no layers or features" in listed["src/app/service.py"]["reason"]

    def test_project_without_layers_still_reports_an_unselected_package(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path, {**_UNLAYERED, "src/client/api.py": "VALUE = 1\n"}
        )

        [found] = violations(root)

        assert (found.code, found.path) == (
            "architecture/uncovered-source",
            "src/client/api.py",
        )
        assert found.hint is not None
        assert "architecture role" not in found.hint

    @pytest.mark.parametrize(
        "role", ["shared: [app.text]", "composition_root: [app.main]"]
    )
    def test_a_named_role_asks_nothing_of_the_other_modules(
        self, tmp_path: Path, role: str
    ) -> None:
        root = write_project(
            tmp_path,
            {
                **_UNLAYERED,
                "smelt.yml": _UNLAYERED["smelt.yml"] + f"architecture:\n  {role}\n",
                "src/app/text.py": "VALUE = 1\n",
                "src/app/main.py": "VALUE = 1\n",
            },
        )

        assert violations(root) == []

    def test_module_outside_the_features_is_still_reported(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                **_UNLAYERED,
                "smelt.yml": _UNLAYERED["smelt.yml"]
                + "architecture:\n  features: {root: app.features}\n",
                "src/app/features/one/model.py": "VALUE = 1\n",
            },
        )

        [found] = violations(root)

        assert found.path == "src/app/service.py"
        assert "unclassified" in found.message

    def test_each_workspace_member_decides_whether_it_has_layers(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n',
                "smelt.yml": "version: 5\nproject: {workspace: uv, source_roots: [src]}\n"
                "rules: {architecture/uncovered-source: on}\n",
                "services/api/smelt.yml": "architecture:\n  layers:\n    domain: []\n"
                "  root_paths:\n    domain: domain\n",
                "services/api/src/api/__init__.py": "",
                "services/api/src/api/domain/model.py": "VALUE = 1\n",
                "services/api/src/api/loose.py": "VALUE = 1\n",
                "services/jobs/src/jobs/__init__.py": "",
                "services/jobs/src/jobs/run.py": "VALUE = 1\n",
            },
        )

        outcome = check(root, CheckOptions(show_coverage=True))

        assert [found.path for found in outcome.report.violations] == [
            "services/api/src/api/loose.py"
        ]
        statuses = {
            entry["path"]: entry["status"]
            for entry in coverage_of(outcome.report)["inventory"]
        }
        assert statuses["services/jobs/src/jobs/run.py"] == "unclassified"

    @pytest.mark.parametrize("setting", ["warning", "hint"])
    def test_strict_coverage_rejects_old_levels(
        self, tmp_path: Path, setting: str
    ) -> None:
        root = _project(
            tmp_path,
            {
                "smelt.yml": CONFIG.replace(
                    "uncovered-source: on", f"uncovered-source: {setting}"
                )
            },
        )

        with pytest.raises(ConfigError, match="uncovered-source"):
            check(root)
