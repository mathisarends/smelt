from __future__ import annotations

from pathlib import Path

import pytest

from smelt.analysis.errors import InvalidOptionError
from smelt.config import ConfigError, LoadedConfig, parse_config
from smelt.config.models import SmeltConfig
from smelt.engine.rules.selection import active_rules, selected_codes
from smelt.engine.rules.usage import rule_meta
from smelt.rules.activation import PolicyActivation
from smelt.rules.registry import build_rule_set

RULES = build_rule_set()
COVERAGE = "architecture/uncovered-source"


def _active(
    extra: dict[str, object],
    *,
    select: tuple[str, ...] = (),
) -> set[str]:
    config = SmeltConfig.model_validate(
        {"version": 5, "project": {"root_packages": ["app"]}, **extra}
    )
    loaded = LoadedConfig(config, Path("smelt.yml"))
    return {rule.code for rule in active_rules(RULES, loaded, select=select)}


class TestSelectors:
    def test_family_selection_enables_opt_in_rules_and_replaces_normal_selection(
        self,
    ) -> None:
        expected = {
            rule.code for rule in RULES.rules if rule.code.startswith("visibility/")
        }

        assert set(_active({}, select=("visibility",))) == expected

    def test_a_selected_opt_in_rule_runs_without_a_config_entry(self) -> None:
        name = "complexity/excess-positional-parameters"

        assert _active({}, select=(name,)) == {name}

    def test_a_selected_rule_runs_once_when_already_enabled(self) -> None:
        name = "complexity/excess-positional-parameters"

        assert _active({"rules": {name: "on"}}, select=(name,)) == {name}

    def test_all_selects_every_supported_rule(self) -> None:
        assert set(_active({}, select=("ALL",))) == {rule.code for rule in RULES.rules}

    def test_off_wins_over_explicit_selection(self) -> None:
        active = _active(
            {"rules": {"architecture/import-cycle": "off"}},
            select=("ALL",),
        )

        assert "architecture/import-cycle" not in active

    def test_an_unknown_selector_names_its_option_and_a_close_match(self) -> None:
        with pytest.raises(
            InvalidOptionError, match=r"--select.*layout/definition-order"
        ):
            _active({}, select=("layout/definition-ordr",))

    def test_retired_smt_prefix_is_rejected_with_the_upgrade_hint(self) -> None:
        with pytest.raises(InvalidOptionError, match="code prefixes"):
            _active({}, select=("smt3",))

    def test_selected_codes_expand_each_selector(self) -> None:
        codes = selected_codes(RULES, ("visibility", "layout/definition-order"))

        assert set(codes) == {
            rule.code for rule in RULES.rules if rule.code.startswith("visibility/")
        } | {"layout/definition-order"}


class TestStrictCoverage:
    @pytest.mark.parametrize("value", ["error", "warning", "hint"])
    def test_coverage_rejects_the_old_levels(self, value: str) -> None:
        with pytest.raises(ValueError, match="uncovered-source"):
            _active({"rules": {COVERAGE: value}})

    def test_a_broad_off_leaves_the_coverage_guard_enabled(self) -> None:
        active = _active({"rules": {COVERAGE: "on", "ALL": "off"}})

        assert COVERAGE in active

    def test_strict_coverage_still_runs_outside_a_select_prefix(self) -> None:
        active = _active({"rules": {COVERAGE: "on"}}, select=("layout",))

        assert COVERAGE in active


class TestRuleMeta:
    def test_default_rules_are_those_a_minimal_configuration_runs(self) -> None:
        defaults = {
            rule.code
            for rule in RULES.rules
            if rule_meta(rule).activation.mode == "default"
        }

        assert _active({"version": 6}) == defaults
        assert _active({"version": 5}) == defaults | {"meta/uncovered-package-facade"}

    def test_catalog_exposes_every_rule_activation_decision(self) -> None:
        modes = {rule.code: rule_meta(rule).activation.mode for rule in RULES.rules}

        assert set(modes.values()) == {"default", "policy", "explicit"}
        for rule in RULES.rules:
            activation = getattr(rule, "activation", None)
            if activation is None:
                assert modes[rule.code] != "policy"
            else:
                assert isinstance(activation, PolicyActivation)
                assert activation.description.strip()
                assert not rule_meta(rule).enabled_by_default

    def test_explicit_checks_only_need_their_switch(self) -> None:
        checks = [
            rule for rule in RULES.rules if rule_meta(rule).activation.mode != "default"
        ]
        assert {rule.name for rule in checks} >= {
            "layout/forbidden-comment",
            "modeling/prefer-domain-exception",
        }
        for rule in checks:
            config, _ = parse_config(
                {
                    "version": 6,
                    "project": {"root_packages": ["app"]},
                    "rules": {rule.code: "on"},
                }
            )
            loaded = LoadedConfig(config, Path("smelt.yml"))
            if rule_meta(rule).activation.mode == "policy":
                with pytest.raises(ConfigError, match=rule.code):
                    active_rules(RULES, loaded)
            else:
                assert rule in active_rules(RULES, loaded), rule.code
