from smelt.diagnostics.legacy_codes import LEGACY_CODES, V2_NAMES
from smelt.rules.base import RuleSet
from smelt.rules.packs import legacy_pack_rules
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import replacement_selectors
from tests.helpers import RULES_REMOVED_SINCE_V3, RULES_SINCE_V3


def test_every_smt_code_names_a_distinct_v2_rule() -> None:
    assert set(LEGACY_CODES.values()) <= V2_NAMES.keys()
    assert len(set(LEGACY_CODES.values())) == len(LEGACY_CODES)


def test_old_codes_are_migration_inputs_only() -> None:
    rules = RuleSet((*build_rule_set().rules, *legacy_pack_rules()))
    assert all(rules.lookup(code) is None for code in V2_NAMES)
    assert {
        target for code in V2_NAMES for target in replacement_selectors(code)
    } - RULES_REMOVED_SINCE_V3 - RULES_SINCE_V3 == {
        rule.name for rule in rules.rules
    } - RULES_SINCE_V3
