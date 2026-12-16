from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.config import load_config
from smelt.engine.check import CheckOptions, run_check
from smelt.engine.inference import infer_config
from smelt.engine.starter_config import render_config
from tests.engine.conftest import DDD_WORKSPACE, load_rendered
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.engine.inferred_config import InferredLayer


def _layers(layers: list[InferredLayer]) -> list[tuple[str, str, list[str]]]:
    return [(layer.name, layer.path, layer.may_depend_on) for layer in layers]


class TestInferConfig:
    def test_partial_mirror_evidence_is_reported_as_counts(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "app/__init__.py": "",
                "app/alpha.py": "",
                "tests/test_alpha.py": "",
                "tests/test_other.py": "",
            },
        )
        inferred = infer_config(tmp_path)

        assert inferred is not None
        text = render_config(inferred)
        assert "1 of 2 test files match this mirror pattern" in text
        assert "Detected a mirrored layout" not in text
        assert "layout: none" in text

    def test_commented_rule_examples_are_valid_once_uncommented(
        self, tmp_path: Path
    ) -> None:
        write_project(tmp_path, {"app/__init__.py": "", "app/alpha.py": ""})
        inferred = infer_config(tmp_path)
        assert inferred is not None
        text = render_config(inferred)
        examples = [
            "#   architecture/import-cycle: error",
            "#   architecture/unclassified-module: warning",
        ]
        assert all(example in text for example in examples)

        enabled = text.replace("\n# rules:\n", "\nrules:\n")
        for example in examples:
            enabled = enabled.replace(example, example.replace("#", " ", 1))
        write_project(tmp_path, {"smelt.yml": enabled})

        loaded = load_config(tmp_path / "smelt.yml")

        assert loaded.config.rules["architecture/import-cycle"] == "error"
        assert loaded.config.rules["architecture/unclassified-module"] == "warning"

    def test_workspace_member_scaffolding_does_not_become_a_package(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["backend", "browser"]\n',
                "backend/src/backend/__init__.py": "",
                "backend/src/backend/features/auth/domain/model.py": "",
                "backend/tests/test_auth.py": "",
                "browser/tool.py": "",
                "browser/src/browser/__init__.py": "",
                "browser/src/browser/app.py": "",
                "deploy/task.py": "",
            },
        )

        inferred = infer_config(tmp_path)

        assert inferred is not None
        assert inferred.root_packages == ["deploy", "backend", "browser"]
        assert not any(".src." in module for module in inferred.wiring)
        (tmp_path / "smelt.yml").write_text(render_config(inferred))
        outcome = run_check(load_config(tmp_path / "smelt.yml"), CheckOptions())
        assert "backend.features.auth.domain.model" in outcome.context.files.sources
        assert "browser.app" in outcome.context.files.sources
        assert not any(".src." in module for module in outcome.context.files.sources)

    def test_presentation_may_use_domain_types_for_mapping(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "src/shop/__init__.py": "",
                "src/shop/domain/__init__.py": "",
                "src/shop/application/__init__.py": "",
                "src/shop/presentation/__init__.py": "",
            },
        )

        inferred = infer_config(tmp_path)

        assert inferred is not None
        assert _layers(inferred.layers) == [
            ("domain", "domain", []),
            ("application", "application", ["domain"]),
            ("presentation", "presentation", ["application", "domain"]),
        ]

    def test_uv_workspace_with_nested_source_roots(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "pyproject.toml": (
                    '[tool.uv.workspace]\nmembers = ["backend", "libs/*"]\n'
                ),
                "backend/pyproject.toml": '[project]\ndependencies = ["dishka>=1"]\n',
                "backend/src/backend/__init__.py": "",
                "backend/src/backend/main.py": "",
                "backend/src/backend/lifespan.py": "",
                "backend/src/backend/features/auth/__init__.py": "",
                "backend/src/backend/features/auth/domain/__init__.py": "",
                "backend/src/backend/features/auth/infrastructure/di.py": (
                    "from dishka import Provider\nclass AuthProvider(Provider): pass\n"
                ),
                "backend/tests/test_auth.py": "",
                "libs/agent/src/agent/__init__.py": "",
                "libs/agent/tests/test_agent.py": "",
                "libs/tokens/src/tokens/__init__.py": "",
            },
        )

        inferred = infer_config(tmp_path)

        assert inferred is not None
        assert inferred.root_packages == ["backend", "agent", "tokens"]
        assert inferred.source_roots == [
            "backend/src",
            "libs/agent/src",
            "libs/tokens/src",
        ]
        assert inferred.test_roots == ["backend/tests", "libs/agent/tests"]
        assert inferred.features_root == "backend.features"
        assert inferred.composition_root == ["backend.main", "backend.lifespan"]
        assert inferred.wiring == ["backend.features.auth.infrastructure.di"]
        config, warnings = load_rendered(tmp_path, render_config(inferred))
        assert warnings == ()
        assert config.architecture.wiring == inferred.wiring

    def test_namespace_member_joins_and_skipped_members_are_named(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "pyproject.toml": (
                    '[tool.uv.workspace]\nmembers = ["backend", "e2e/stack", "web"]\n'
                ),
                "backend/src/backend/__init__.py": "",
                "e2e/stack/pyproject.toml": (
                    "[tool.uv.build-backend]\nnamespace = true\n"
                ),
                "e2e/stack/src/e2e_stack/server/__init__.py": "",
                "e2e/stack/tests/test_server.py": "",
                "web/package.json": "{}",
            },
        )

        inferred = infer_config(tmp_path)

        assert inferred is not None
        assert inferred.root_packages == ["backend", "e2e_stack"]
        assert inferred.source_roots == ["backend/src", "e2e/stack/src"]
        assert inferred.test_roots == ["e2e/stack/tests"]
        rendered = render_config(inferred)
        assert (
            "  # not analyzed: workspace member web "
            "(no Python package in src/ or the member directory)\n"
        ) in rendered
        config, warnings = load_rendered(tmp_path, rendered)
        assert warnings == ()
        assert config.project.root_packages == ["backend", "e2e_stack"]

    def test_features_root_with_layers(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "src/shop/__init__.py": "",
                "src/shop/bootstrap.py": "",
                "src/shop/common/__init__.py": "",
                "src/shop/features/__init__.py": "",
                "src/shop/features/cart/__init__.py": "",
                "src/shop/features/cart/domain/__init__.py": "",
                "src/shop/features/cart/infra/__init__.py": "",
                "src/shop/features/orders/__init__.py": "",
                "src/shop/features/orders/domain/__init__.py": "",
                "src/shop/features/orders/use_cases/__init__.py": "",
                "tests/test_cart.py": "",
                "pyproject.toml": '[project]\ndependencies = ["dependency-injector>=4"]\n',
            },
        )

        inferred = infer_config(tmp_path)

        assert inferred is not None
        assert (inferred.source_roots, inferred.root_packages) == (["src"], ["shop"])
        assert inferred.features_root == "shop.features"
        assert inferred.features == ["cart", "orders"]
        assert _layers(inferred.layers) == [
            ("domain", "domain", []),
            ("application", "use_cases", ["domain"]),
            ("infrastructure", "infra", ["domain", "application"]),
        ]
        assert inferred.shared == ["shop.common"]
        assert inferred.composition_root == ["shop.bootstrap"]
        assert inferred.mirror is None

    def test_rendered_layers_are_enforced_without_a_second_declaration(
        self, tmp_path: Path
    ) -> None:
        write_project(
            tmp_path,
            {
                "app/__init__.py": "",
                "app/domain/__init__.py": "",
                "app/domain/model.py": "from app.infra import db\n",
                "app/infra/__init__.py": "",
                "app/infra/db.py": "",
            },
        )
        inferred = infer_config(tmp_path)
        assert inferred is not None
        write_project(tmp_path, {"smelt.yml": render_config(inferred)})
        loaded = load_config(tmp_path / "smelt.yml")

        assert loaded.config.architecture.layers
        assert loaded.config.rules == {}
        report = run_check(loaded, CheckOptions()).report
        assert [(item.rule, item.severity.value) for item in report.violations] == [
            ("architecture/forbidden-layer-dependency", "error")
        ]

    def test_feature_pattern_without_container(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "app/__init__.py": "",
                "app/billing/__init__.py": "",
                "app/billing/domain/__init__.py": "",
                "app/billing/api/__init__.py": "",
                "app/voice/__init__.py": "",
                "app/voice/domain/__init__.py": "",
                "app/voice/api/__init__.py": "",
                "tests/voice/test_calls.py": "",
            },
        )

        inferred = infer_config(tmp_path)

        assert inferred is not None
        assert inferred.features_pattern == "app.{feature}"
        assert _layers(inferred.layers) == [
            ("domain", "domain", []),
            ("presentation", "api", ["domain"]),
        ]
        assert inferred.mirror is None

    def test_plain_package_without_structure(self, tmp_path: Path) -> None:
        write_project(tmp_path, {"tool/__init__.py": "", "tool/cli.py": ""})

        inferred = infer_config(tmp_path)

        assert inferred is not None
        assert (inferred.root_packages, inferred.layers) == (["tool"], [])
        assert inferred.has_features is False

    def test_no_python_package(self, tmp_path: Path) -> None:
        write_project(tmp_path, {"README.md": "hi"})

        assert infer_config(tmp_path) is None


class TestDddWorkspace:
    def test_settings_modules_are_shared(self, tmp_path: Path) -> None:
        inferred = infer_config(write_project(tmp_path, DDD_WORKSPACE))

        assert inferred is not None
        assert inferred.shared == ["backend.env"]

    def test_central_packages_get_a_layer(self, tmp_path: Path) -> None:
        inferred = infer_config(write_project(tmp_path, DDD_WORKSPACE))

        assert inferred is not None
        # no feature has a presentation layer, so backend.presentation stays open
        assert inferred.modules == {"backend.platform": "infrastructure"}
        assert inferred.unclassified_roots == ["agent"]

    def test_wiring_collapses_into_patterns(self, tmp_path: Path) -> None:
        inferred = infer_config(write_project(tmp_path, DDD_WORKSPACE))

        assert inferred is not None
        assert inferred.wiring == [
            "backend.features.*.infrastructure.di",
            "backend.platform.*.di",
        ]

    def test_mirror_layout_with_root_package(self, tmp_path: Path) -> None:
        inferred = infer_config(write_project(tmp_path, DDD_WORKSPACE))

        assert inferred is not None
        assert inferred.mirror is not None
        config, warnings = load_rendered(tmp_path, render_config(inferred))
        assert warnings == ()
        assert config.tests.mirror == "{root}/{path}/test_{module}.py"
        assert config.tests.layout == "none"
        assert config.structure.forbidden_names == []
        assert config.architecture.layers["infrastructure"].modules == [
            "backend.platform"
        ]
