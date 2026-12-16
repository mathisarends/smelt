from smelt.diagnostics.legacy_codes import LEGACY_CODES, V2_NAMES
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import v3_rule_name

# Rules introduced after the v3 cutover have no previous name to migrate from.
_ADDED_AFTER_V3 = {"complexity/unused-definition", "docs/excess-instruction-words"}


def test_every_smt_code_names_a_distinct_v2_rule() -> None:
    assert set(LEGACY_CODES.values()) <= V2_NAMES.keys()
    assert len(set(LEGACY_CODES.values())) == len(LEGACY_CODES)


def test_old_codes_are_migration_inputs_only() -> None:
    rules = build_rule_set()
    assert all(rules.lookup(code) is None for code in V2_NAMES)
    assert {v3_rule_name(name) for name in V2_NAMES.values()} == {
        rule.name for rule in rules.rules
    } - _ADDED_AFTER_V3
