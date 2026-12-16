from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config.errors import ConfigError
from smelt.engine.limit_migration import (
    configured_rules,
    migrate_limits,
    preserve_limit_caps,
    severity_rank,
)
from smelt.engine.policy_document import load_policy
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    from ruamel.yaml.comments import CommentedMap

CATALOG = build_rule_set(lazy=True)
POSITIONAL = "complexity/excess-positional-parameters"


def _migrated(
    text: str, *, inherited: frozenset[str] = frozenset()
) -> tuple[CommentedMap, list[str]]:
    _, root = load_policy(text)
    notes: list[str] = []
    migrate_limits(root, CATALOG, notes, inherited_rules=inherited)
    return root, notes


class TestMigrateLimits:
    def test_a_limit_joins_the_severity_of_its_rule_entry(self) -> None:
        root, notes = _migrated(
            f"style: {{max_positional_parameters: 3}}\nrules: {{{POSITIONAL}: error}}\n"
        )

        assert dict(root["rules"][POSITIONAL]) == {
            "severity": "error",
            "max": 3,
        }
        assert "style" not in root
        assert notes == [
            f"Moved style.max_positional_parameters to rules.{POSITIONAL}.max."
        ]

    def test_a_new_entry_keeps_the_cap_of_a_family_selector(self) -> None:
        root, _ = _migrated(
            "style: {max_positional_parameters: 3}\nrules: {complexity: hint}\n"
        )

        assert dict(root["rules"][POSITIONAL]) == {
            "severity": "hint",
            "max": 3,
        }

    def test_an_inherited_rule_receives_only_the_limit(self) -> None:
        root, _ = _migrated(
            "style: {max_positional_parameters: 3}\n",
            inherited=frozenset({POSITIONAL}),
        )

        assert dict(root["rules"][POSITIONAL]) == {"max": 3}

    def test_a_reasoned_limit_keeps_its_reason(self) -> None:
        root, _ = _migrated(
            "style:\n  max_positional_parameters: {value: 2, reason: Named input.}\n"
        )

        entry = root["rules"][POSITIONAL]
        assert (entry["max"], entry["reason"]) == (2, "Named input.")

    def test_an_override_limit_stays_in_the_override(self) -> None:
        root, _ = _migrated(
            "style:\n  overrides:\n    api:\n      match: app.api\n"
            "      max_positional_parameters: 2\n"
        )

        api = root["style"]["overrides"]["api"]
        assert "max_positional_parameters" not in api
        assert api["rules"][POSITIONAL]["max"] == 2


class TestPreserveLimitCaps:
    def test_a_rule_capped_by_a_family_selector_is_named_with_the_cap(self) -> None:
        _, root = load_policy("rules: {complexity: hint}\n")
        notes: list[str] = []

        preserve_limit_caps(
            root["rules"], CATALOG, frozenset({POSITIONAL}), notes=notes
        )

        assert root["rules"][POSITIONAL] == "hint"
        assert notes == [f"Preserved {POSITIONAL} severity hint from a broad selector."]

    def test_a_rule_without_a_cap_is_left_out(self) -> None:
        _, root = load_policy("rules: {typing: hint}\n")

        preserve_limit_caps(root["rules"], CATALOG, frozenset({POSITIONAL}), notes=[])

        assert POSITIONAL not in root["rules"]


class TestConfiguredRules:
    def test_rules_with_a_severity_count_as_configured(self) -> None:
        settings = {POSITIONAL: "off", "layout/definition-order": {"max": 2}}

        assert configured_rules(settings, CATALOG) == {POSITIONAL}

    def test_a_missing_rules_map_configures_nothing(self) -> None:
        assert configured_rules(None, CATALOG) == set()


class TestSeverityRank:
    def test_on_takes_the_default_severity(self) -> None:
        assert severity_rank("on", "warning") == severity_rank("warning", "error")

    def test_an_entry_is_ranked_by_its_severity(self) -> None:
        assert severity_rank({"severity": "hint"}, "error") < severity_rank(
            "error", "error"
        )

    def test_an_unknown_severity_cannot_be_merged(self) -> None:
        with pytest.raises(ConfigError, match="cannot merge unknown severity"):
            severity_rank("fatal", "error")
