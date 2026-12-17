from __future__ import annotations

from pathlib import Path

import pytest

from smelt.analysis.errors import InvalidOptionError
from smelt.config import ConfigError
from smelt.config.loader import LoadedConfig
from smelt.config.models import SmeltConfig
from smelt.diagnostics.report import RuleActivation
from smelt.diagnostics.violation import Severity
from smelt.engine.rule_selection import active_rules, rule_meta, selected_codes
from smelt.rules.activation import PolicyActivation
from smelt.rules.registry import build_rule_set

RULES = build_rule_set()
COVERAGE = "architecture/uncovered-source"


def _active(
    extra: dict[str, object],
    *,
    select: tuple[str, ...] = (),
    ignore: tuple[str, ...] = (),
) -> dict[str, Severity]:
    config = SmeltConfig.model_validate(
        {"version": 3, "project": {"root_packages": ["app"]}, **extra}
    )
    loaded = LoadedConfig(config, Path("smelt.yml"))
    return {
        rule.code: severity
        for rule, severity in active_rules(RULES, loaded, select=select, ignore=ignore)
    }


class TestSelectors:
    def test_family_selection_enables_opt_in_rules_and_replaces_normal_selection(
        self,
    ) -> None:
        expected = {
            rule.code for rule in RULES.rules if rule.code.startswith("visibility/")
        }

        assert set(_active({}, select=("visibility",))) == expected

    def test_a_selected_opt_in_rule_runs_at_its_catalog_severity(self) -> None:
        name = "complexity/excess-positional-parameters"

        assert _active({}, select=(name,)) == {name: Severity.WARNING}

    def test_a_rules_entry_sets_the_severity_of_a_selected_rule(self) -> None:
        name = "complexity/excess-positional-parameters"

        assert _active({"rules": {name: "error"}}, select=(name,)) == {
            name: Severity.ERROR
        }

    def test_all_selects_every_supported_rule(self) -> None:
        assert set(_active({}, select=("ALL",))) == {rule.code for rule in RULES.rules}

    def test_off_and_ignore_win_over_explicit_selection(self) -> None:
        active = _active(
            {"rules": {"architecture/import-cycle": "off"}},
            select=("ALL",),
            ignore=("layout",),
        )

        assert "architecture/import-cycle" not in active
        assert not any(code.startswith("layout/") for code in active)
        assert _active({}, ignore=("ALL",)) == {}

    def test_an_unknown_selector_names_its_option_and_a_close_match(self) -> None:
        with pytest.raises(
            InvalidOptionError, match=r"--ignore.*layout/definition-order"
        ):
            _active({}, ignore=("layout/definition-ordr",))

    def test_retired_smt_prefix_is_rejected_with_the_upgrade_hint(self) -> None:
        with pytest.raises(InvalidOptionError, match="code prefixes"):
            _active({}, select=("smt3",))

    def test_selected_codes_expand_each_selector(self) -> None:
        codes = selected_codes(RULES, ("visibility", "layout/definition-order"))

        assert set(codes) == {
            rule.code for rule in RULES.rules if rule.code.startswith("visibility/")
        } | {"layout/definition-order"}


class TestStrictCoverage:
    def test_ignore_all_cannot_silence_the_coverage_guard(self) -> None:
        with pytest.raises(InvalidOptionError, match="strict coverage"):
            _active({"rules": {COVERAGE: "error"}}, ignore=("ALL",))

    @pytest.mark.parametrize("value", ["warning", "hint"])
    def test_the_coverage_guard_only_reports_errors(self, value: str) -> None:
        with pytest.raises(ConfigError, match="always reports errors"):
            _active({"rules": {COVERAGE: value}})

    def test_a_broad_off_leaves_the_coverage_guard_enabled(self) -> None:
        active = _active({"rules": {COVERAGE: "error", "ALL": "off"}})

        assert active[COVERAGE] is Severity.ERROR

    def test_strict_coverage_still_runs_outside_a_select_prefix(self) -> None:
        active = _active({"rules": {COVERAGE: "error"}}, select=("layout",))

        assert active[COVERAGE] is Severity.ERROR


class TestRuleMeta:
    def test_default_rules_are_those_a_minimal_configuration_runs(self) -> None:
        defaults = {
            rule.code
            for rule in RULES.rules
            if rule_meta(rule).activation.mode == "default"
        }

        assert defaults == set(_active({}))

    def test_catalog_exposes_every_rule_activation_decision(self) -> None:
        modes = {rule.code: rule_meta(rule).activation.mode for rule in RULES.rules}

        assert set(modes.values()) == {"default", "policy", "explicit"}
        for rule in RULES.rules:
            activation = getattr(rule, "activation", None)
            assert (modes[rule.code] == "policy") == (activation is not None)
            if activation is not None:
                assert isinstance(activation, PolicyActivation)
                assert activation.description.strip()
                assert not rule_meta(rule).enabled_by_default

    def test_an_explicit_rule_names_the_policy_it_needs(self) -> None:
        rule = RULES.lookup("tests/missing-mirror-test")
        assert rule is not None

        assert rule_meta(rule).activation == RuleActivation(
            "explicit",
            "Enable by rule setting or --select. "
            "It finds nothing unless tests.layout is mirror.",
        )
