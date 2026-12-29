from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.config import load_config
from smelt.config.architecture import CrossFeatureAllowance
from smelt.engine.inference import infer_config
from smelt.engine.starter_config import render_config
from smelt.rules.registry import build_rule_set
from tests.engine.conftest import DDD_WORKSPACE, load_rendered
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


class TestRenderConfig:
    def test_maintainability_starter_lists_only_explicit_core_rules(
        self, tmp_path: Path
    ) -> None:
        write_project(tmp_path, {"app/__init__.py": "", "app/alpha.py": ""})
        inferred = infer_config(tmp_path)
        assert inferred is not None

        text = render_config(inferred, maintainability=True)

        rules = build_rule_set(lazy=True).rules
        explicit = [
            rule.name
            for rule in rules
            if rule.integration is None
            and getattr(rule, "activation", None) is None
            and not rule.enabled_by_default
        ]
        assert all(text.count(f"{name}:") == 1 for name in explicit)
        assert all(rule.name not in text for rule in rules if rule.integration)
        assert "idioms/fallback-on-falsy-value: on" in text
        assert "meta/unused-suppression" not in text
        assert "\n# rules:\n" not in text
        write_project(tmp_path, {"smelt.yml": text})
        assert load_config(tmp_path / "smelt.yml").config.rules

    def test_adoption_exposes_coverage_decisions(self, tmp_path: Path) -> None:
        inferred = infer_config(write_project(tmp_path, DDD_WORKSPACE))
        assert inferred is not None

        rendered = render_config(inferred)

        assert "version: 5" in rendered
        assert "layer_paths: by_name" in rendered
        assert "    domain: []" in rendered
        assert "default_third_party: allow" in rendered
        assert "#   domain: {default: deny" in rendered
        assert "transitive: false  # direct imports only" in rendered
        assert "    allow: {}" in rendered
        assert "pair applies to ALL features" not in rendered

    def test_rendered_config_is_valid(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "src/shop/__init__.py": "",
                "src/shop/main.py": "",
                "src/shop/shared/__init__.py": "",
                "src/shop/features/__init__.py": "",
                "src/shop/features/cart/__init__.py": "",
                "src/shop/features/cart/domain/__init__.py": "",
                "src/shop/features/cart/application/__init__.py": "",
                "tests/cart/test_add.py": "",
            },
        )
        inferred = infer_config(tmp_path)
        assert inferred is not None

        config, diagnostics = load_rendered(tmp_path, render_config(inferred))

        assert diagnostics == ()
        assert config.architecture.features is not None
        assert config.architecture.features.root == "shop.features"
        assert config.architecture.cross_feature.allow == ()
        assert config.tests.layout == "none"

    def test_cross_feature_example_names_real_features(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                "src/shop/__init__.py": "",
                "src/shop/features/cart/application/__init__.py": "",
                "src/shop/features/orders/application/__init__.py": "",
            },
        )
        inferred = infer_config(tmp_path)
        assert inferred is not None

        rendered = render_config(inferred)
        uncommented = rendered.replace("allow: {}  #", "allow:  #").replace(
            "    #   orders.", "      orders."
        )
        config, _ = load_rendered(tmp_path, uncommented)

        [allowance] = config.architecture.cross_feature.allow
        assert "    #   orders.application: [cart.application]\n" in rendered
        assert isinstance(allowance, CrossFeatureAllowance)
        assert allowance.components() == (
            "orders",
            "application",
            "cart",
            "application",
        )
