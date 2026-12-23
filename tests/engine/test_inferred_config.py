from __future__ import annotations

import pytest

from smelt.engine.inferred_config import InferredConfig


class TestInferredConfig:
    @pytest.mark.parametrize(
        ("root", "pattern"), [("shop.features", None), (None, "shop.*.domain")]
    )
    def test_a_features_root_or_pattern_declares_features(
        self, root: str | None, pattern: str | None
    ) -> None:
        inferred = InferredConfig(["shop"], ["."], ["tests"])
        inferred.features_root = root
        inferred.features_pattern = pattern

        assert inferred.has_features

    def test_a_project_without_either_has_no_features(self) -> None:
        assert not InferredConfig(["shop"], ["."], ["tests"]).has_features
