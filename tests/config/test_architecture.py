from __future__ import annotations

import pytest
from pydantic import ValidationError

from smelt.config.architecture import (
    CrossFeatureConfig,
    FeaturesConfig,
    ImporterPolicy,
    LayerConfig,
    MemberBoundaryConfig,
    PackageBoundary,
    PackageTarget,
    ThirdPartyPolicy,
)


class TestFeaturesConfig:
    @pytest.mark.parametrize(
        "spec",
        [
            pytest.param({}, id="neither-root-nor-pattern"),
            pytest.param(
                {"root": "app.features", "pattern": "app.{feature}"},
                id="both-root-and-pattern",
            ),
        ],
    )
    def test_exactly_one_of_root_or_pattern_is_required(
        self, spec: dict[str, str]
    ) -> None:
        with pytest.raises(ValidationError, match="exactly one of `root` or `pattern`"):
            FeaturesConfig.model_validate(spec)

    @pytest.mark.parametrize(
        ("pattern", "message"),
        [
            ("app.{feature}.domain", 'must end with a "{feature}" segment'),
            ("{feature}", "needs a package before {feature}"),
        ],
    )
    def test_a_pattern_ends_in_one_feature_segment(
        self, pattern: str, message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message.replace("{", r"\{")):
            FeaturesConfig(pattern=pattern)


class TestThirdPartyPolicy:
    def test_a_bare_policy_is_its_default(self) -> None:
        assert ThirdPartyPolicy.model_validate("deny") == ThirdPartyPolicy(
            default="deny"
        )

    @pytest.mark.parametrize(
        ("spec", "message"),
        [
            ({"allow": ["httpx"]}, "`allow` is only valid with `default: deny`"),
            (
                {"default": "deny", "deny": ["httpx"]},
                "`deny` is only valid with `default: allow`",
            ),
        ],
    )
    def test_entries_must_differ_from_the_default(
        self, spec: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            ThirdPartyPolicy.model_validate(spec)


class TestLayerConfig:
    def test_a_layer_needs_a_path_or_modules(self) -> None:
        with pytest.raises(ValidationError, match="a layer requires path or modules"):
            LayerConfig()

    @pytest.mark.parametrize(
        "spec",
        [
            pytest.param({"path": "domain/models"}, id="slash-in-path"),
            pytest.param({"modules": ["app..db"]}, id="empty-module-segment"),
        ],
    )
    def test_paths_and_modules_are_dotted_names(self, spec: dict[str, object]) -> None:
        with pytest.raises(ValidationError, match="is not a dotted module name"):
            LayerConfig.model_validate(spec)


class TestCrossFeatureConfig:
    def test_dependencies_read_as_labels_with_the_exposed_layers(self) -> None:
        config = CrossFeatureConfig.model_validate(
            {
                "dependencies": {"orders": ["cart", "users"]},
                "exposes": {"cart": ["contracts", "domain"]},
            }
        )

        assert config.labels() == [
            "orders -> cart (contracts, domain)",
            "orders -> users (exposes nothing)",
        ]

    @pytest.mark.parametrize(
        ("spec", "message"),
        [
            pytest.param(
                {"allow": ["app -> app"], "dependencies": {"orders": ["cart"]}},
                "set either `allow` or `dependencies` with `exposes`",
                id="both-forms",
            ),
            pytest.param(
                {"default": "allow", "exposes": {"cart": ["domain"]}},
                "only valid with `default: deny`",
                id="open-default",
            ),
        ],
    )
    def test_one_form_decides_the_policy(
        self, spec: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            CrossFeatureConfig.model_validate(spec)

    def test_allowances_read_as_labels_and_fields(self) -> None:
        config = CrossFeatureConfig.model_validate(
            {"allow": ["app -> app", {"from": "orders.app", "to": "cart.domain"}]}
        )

        assert config.labels() == ["app -> app", "orders.app -> cart.domain"]
        assert config.entries() == [
            {
                "source_feature": None,
                "source_layer": "app",
                "target_feature": None,
                "target_layer": "app",
            },
            {
                "source_feature": "orders",
                "source_layer": "app",
                "target_feature": "cart",
                "target_layer": "domain",
            },
        ]

    @pytest.mark.parametrize(
        ("allow", "message"),
        [
            ("app to app", 'must look like "layer -> layer"'),
            ({"from": "orders", "to": "cart.domain"}, 'must look like "feature.layer"'),
        ],
    )
    def test_malformed_allowances_are_rejected(
        self, allow: object, message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            CrossFeatureConfig.model_validate({"allow": [allow]})


class TestMemberBoundaryConfig:
    def test_globs_are_normalized_and_deduplicated(self) -> None:
        config = MemberBoundaryConfig(may_depend_on=("libs\\core", "libs/./core"))

        assert config.may_depend_on == ("libs/core",)

    @pytest.mark.parametrize("glob", ["", "/libs", "C:/libs", "../libs"])
    def test_globs_stay_inside_the_workspace(self, glob: str) -> None:
        with pytest.raises(ValidationError, match="workspace-relative"):
            MemberBoundaryConfig(may_depend_on=(glob,))


class TestPackageBoundary:
    def test_a_wildcard_matches_whole_segments_only(self) -> None:
        assert PackageTarget(match="app.*.api").match == "app.*.api"
        with pytest.raises(ValidationError, match="whole-segment"):
            PackageTarget(match="app.api*")

    def test_public_entries_are_relative_patterns_or_the_facade(self) -> None:
        boundary = PackageBoundary(match="app", public=(".", "api.**", "api.**"))

        assert boundary.public == (".", "api.**")
        with pytest.raises(ValidationError, match="relative dotted module patterns"):
            PackageBoundary(match="app", public=("/api",))

    def test_symbols_need_an_exact_public_entry(self) -> None:
        with pytest.raises(ValidationError, match="exact entry in public"):
            PackageBoundary(
                match="app", public=("api.*",), symbols={"api.*": {"app.web": ("X",)}}
            )

    def test_counting_tests_needs_an_export_threshold(self) -> None:
        with pytest.raises(ValidationError, match="requires min_importers_to_export"):
            PackageBoundary(match="app", count_tests=True)


class TestImporterPolicy:
    def test_whole_segments_can_vary_inside_an_importer(self) -> None:
        selectors = ("app.*", "app.*.feature", "app.*.adapters.**")
        assert ImporterPolicy(only=selectors).only == selectors

    @pytest.mark.parametrize(
        "selector",
        ["app/cli", "app.**.cli", "app.feat*.feature", "app..cli", "**", "app.**.**"],
    )
    def test_wildcards_need_a_whole_segment(self, selector: str) -> None:
        with pytest.raises(ValidationError, match="whole-segment"):
            ImporterPolicy(only=(selector,))
