import pytest
from pydantic import ValidationError

from smelt.config.models import (
    UNCOVERED_SOURCE,
    ErrorPolicy,
    IgnoreEntry,
    MemberConfig,
    OrderingConfig,
    PackagePolicy,
    ProjectConfig,
    RuleOverride,
    SmeltConfig,
    StyleConfig,
)
from smelt.config.models import (
    TestsConfig as _TestsConfig,
)


def _config(**sections: object) -> SmeltConfig:
    return SmeltConfig.model_validate({"version": 3, "project": {}, **sections})


class TestRuleOverride:
    @pytest.mark.parametrize(
        ("entry", "message"),
        [
            ({}, "must set a severity or a rule parameter"),
            ({"severity": "error"}, "reason is required"),
            ({"max": 3, "reason": "  "}, "reason must not be blank"),
            ({"reason_pattern": " "}, "reason_pattern must not be empty"),
            ({"reason_pattern": "("}, "is not a valid regular expression"),
            ({"forbidden_patterns": ["^test_1", "test_2"]}, r"1\n.*must start with \^"),
            ({"forbidden_patterns": ["^test_("]}, "not a valid regular expression"),
        ],
        ids=[
            "empty",
            "severity-only",
            "blank-reason",
            "blank-pattern",
            "bad-pattern",
            "unanchored-name-pattern",
            "bad-name-pattern",
        ],
    )
    def test_an_entry_explains_itself_or_sets_a_parameter(
        self, entry: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            RuleOverride.model_validate(entry)


class TestProjectConfig:
    def test_roots_are_normalized_once(self) -> None:
        project = ProjectConfig.model_validate(
            {"source_roots": ["src/", ".\\src", "libs/../app"]}
        )

        assert project.source_roots == ["src", "app"]

    def test_root_packages_are_top_level(self) -> None:
        with pytest.raises(ValidationError, match="must be a top-level package name"):
            ProjectConfig(root_packages=["app.domain"])

    def test_reasoned_and_plain_exclusions_select_the_same_way(self) -> None:
        project = ProjectConfig.model_validate(
            {"exclude": ["old/**", {"path": " gen/** ", "reason": "Generated."}]}
        )

        assert project.exclude_patterns == ["old/**", "gen/**"]


class TestOrderingConfig:
    MODULE = OrderingConfig().module

    @pytest.mark.parametrize(
        ("module", "message"),
        [
            (MODULE[:-1], "every module category exactly once"),
            ([*MODULE, MODULE[0]], "every module category exactly once"),
            ([MODULE[-1], *MODULE[:-1]], "must start with docstring"),
        ],
        ids=["missing", "repeated", "main-guard-first"],
    )
    def test_a_module_order_places_every_category(
        self, module: list[str], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            OrderingConfig.model_validate({"module": module})

    def test_public_methods_come_before_private_ones(self) -> None:
        order = ["class-attributes", "init", "dunders", "private", "public"]

        with pytest.raises(ValidationError, match="requires public before private"):
            OrderingConfig.model_validate({"class": order})


class TestPackagePolicy:
    @pytest.mark.parametrize(
        ("option", "message"),
        [
            ({"bases": {"BaseModel": "app.Model"}}, "fully qualified class names"),
            ({"bases": {"app.Model": "app.Model"}}, "cannot replace itself"),
            ({"forbidden_class_affixes": ["_Base"]}, "expected a class-name affix"),
            ({"third_party_reexports": ["a.b"]}, "must be top-level import names"),
        ],
        ids=["bare-base", "same-base", "private-affix", "dotted-reexport"],
    )
    def test_names_have_the_form_their_rule_compares(
        self, option: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            PackagePolicy.model_validate(option)

    def test_errors_allow_only_builtin_exceptions(self) -> None:
        assert ErrorPolicy(allow=["TypeError"]).allow == ["TypeError"]
        with pytest.raises(ValidationError, match="must be builtin exception names"):
            ErrorPolicy(allow=["TypeError", "print"])


class TestReasonedStyle:
    def test_an_inline_reason_is_read_and_written_beside_its_value(self) -> None:
        raw = {"comments": {"value": "forbid", "reason": "Names explain the code."}}

        style = StyleConfig.model_validate(raw)

        assert style.comments == "forbid"
        assert style.reasons == {"comments": "Names explain the code."}
        assert style.model_dump(exclude_none=True)["comments"] == raw["comments"]

    @pytest.mark.parametrize(
        ("style", "message"),
        [
            (
                {"reasons": {"comments": "Why."}},
                "reasons.comments must explain a style option set here",
            ),
            (
                {
                    "comments": {"value": "forbid", "reason": "Here."},
                    "reasons": {"comments": "There."},
                },
                "comments already has a reason",
            ),
            ({"comments": {"value": "forbid"}}, "comments: Field required"),
        ],
        ids=["unset-option", "two-reasons", "no-reason"],
    )
    def test_a_reason_belongs_to_exactly_one_option(
        self, style: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            StyleConfig.model_validate(style)


class TestTestsConfig:
    def test_rule_parameters_point_to_their_rule(self) -> None:
        with pytest.raises(
            ValidationError,
            match=r"move tests\.skip_reason_pattern to rules\.tests/missing-skip-reason",
        ):
            _TestsConfig.model_validate({"skip_reason_pattern": "JIRA"})

    def test_quality_globs_are_normalized(self) -> None:
        tests = _TestsConfig(quality_exclude=["tests\\e2e\\**", "./tests/e2e/**"])

        assert tests.quality_exclude == ["tests/e2e/**"]

    @pytest.mark.parametrize("glob", ["", "/tests/**", "C:\\tests", "../tests/**"])
    def test_quality_globs_stay_inside_the_project(self, glob: str) -> None:
        with pytest.raises(ValidationError, match="nonempty project-relative paths"):
            _TestsConfig(quality_exclude=[glob])


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"reason": "Old."}, "needs `modules` or `paths`"),
        ({"paths": ["old/**"], "reason": " "}, "`reason` must not be empty"),
    ],
    ids=["no-scope", "blank-reason"],
)
def test_an_ignore_entry_has_a_scope_and_a_reason(
    entry: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        IgnoreEntry.model_validate({"rule": "ALL", **entry})


class TestMemberConfig:
    @pytest.mark.parametrize("debt", ["", ".", "/debt.json", "C:/debt.json", "../d"])
    def test_debt_stays_inside_the_member(self, debt: str) -> None:
        with pytest.raises(ValidationError, match="member-relative file"):
            MemberConfig(debt=debt)

    def test_an_empty_architecture_leaves_the_member_to_the_root_policy(self) -> None:
        member = MemberConfig.model_validate({"architecture": {}})

        assert member.architecture is None
        assert not member.governs_architecture


class TestCompiledPolicy:
    def test_rule_limits_reach_the_policy_of_their_scope(self) -> None:
        rule = "complexity/excess-positional-parameters"
        config = _config(
            rules={rule: {"max": 4, "reason": "Calls stay readable."}},
            overrides={"api": {"match": "app.api", "rules": {rule: {"max": 7}}}},
        )

        assert config.structure.max_positional_parameters == 4
        assert config.structure.reasons == {
            "max_positional_parameters": "Calls stay readable."
        }
        contract = config.structure.contracts["api"]
        assert contract.max_positional_parameters == 7
        assert (contract.style_location, contract.style_override) == (
            "overrides.api",
            True,
        )

    def test_test_rule_parameters_reach_the_test_settings(self) -> None:
        config = _config(
            rules={"tests/missing-skip-reason": {"reason_pattern": "PROJ-"}}
        )

        assert config.tests.skip_reason_pattern == "PROJ-"

    @pytest.mark.parametrize(
        ("sections", "message"),
        [
            (
                {"overrides": {"api": {"match": "app.api"}}},
                "overrides.api has no style policy",
            ),
            (
                {"architecture": {"packages": {"api": {"match": "app.api"}}}},
                "architecture.packages.api has no package policy",
            ),
            (
                {
                    "architecture": {
                        "packages": {"api": {"match": "app.api", "public": ["."]}}
                    },
                    "overrides": {
                        "api": {"match": "app.web", "rules": {"modeling": "off"}}
                    },
                },
                "must use the same match",
            ),
        ],
        ids=["empty-override", "empty-package", "different-match"],
    )
    def test_a_package_policy_says_something_about_one_package(
        self, sections: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValidationError, match=message):
            _config(**sections)


class TestStrictCoverage:
    def test_the_last_layer_that_names_the_rule_decides(self) -> None:
        config = _config()

        enabled = config.with_rule_layers([{UNCOVERED_SOURCE: "error"}, {}])
        disabled = config.with_rule_layers(
            [{UNCOVERED_SOURCE: "error"}, {UNCOVERED_SOURCE: "off"}]
        )

        assert enabled.strict_coverage
        assert not disabled.strict_coverage

    def test_enabling_it_for_one_run_leaves_the_config_alone(self) -> None:
        config = _config()

        assert config.with_strict_coverage().strict_coverage
        assert not config.strict_coverage
