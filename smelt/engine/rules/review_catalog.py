from __future__ import annotations

from collections import Counter
from copy import copy
from typing import TYPE_CHECKING

from smelt.diagnostics.legacy_codes import V2_NAMES
from smelt.rules.activation import PolicyActivation, option_policy
from smelt.rules.base import RuleSet
from smelt.rules.packs import legacy_pack_rules
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import (
    SPLIT_RULES,
    migration_catalog,
    removed_rule,
    v2_rule_name,
    v2_rule_names,
    v3_rule_name,
)

if TYPE_CHECKING:
    from smelt.rules.base import RuleContract

MERGED_NAMES = {
    name
    for name, count in Counter(map(v3_rule_name, V2_NAMES.values())).items()
    if count > 1
}
_V2_POLICY = {
    "ARC003": PolicyActivation(
        "A layer's third_party policy restricts dependencies.",
        lambda config: any(
            layer.third_party.default == "deny" or layer.third_party.deny
            for layer in config.architecture.layers.values()
        ),
    ),
    "LAY001": PolicyActivation(
        "style.forbidden_names contains naming restrictions.",
        lambda config: bool(config.structure.forbidden_names),
    ),
    "LAY003": option_policy(
        "private_modules",
        "style or a package override sets private_modules to forbid.",
        lambda value: value == "forbid",
    ),
    "VIS004": option_policy(
        "public_attribute_boundary",
        "style or a package override sets public_attribute_boundary.",
        required=False,
    ),
    "VIS001": None,
    "VIS002": None,
    "VIS009": None,
    "VIS010": None,
}


def review_catalog() -> RuleSet:
    current = {rule.name: rule for rule in build_rule_set(lazy=True).rules}
    current.update((rule.name, rule) for rule in legacy_pack_rules())
    rules: list[RuleContract] = []
    for code, name in V2_NAMES.items():
        if removed_rule(name):
            continue
        target = v3_rule_name(name)
        template = SPLIT_RULES[target][0] if target in SPLIT_RULES else target
        rule = copy(current[template])
        rule.name = name
        if target in SPLIT_RULES:
            rule.code = target
        if target in MERGED_NAMES or target.startswith("api/"):
            rule.code = code
        if code in _V2_POLICY:
            rule.__dict__["activation"] = _V2_POLICY[code]
        rules.append(rule)
    return _ReviewRuleSet(tuple(rules))


class _ReviewRuleSet(RuleSet):
    def selectors(self) -> dict[str, str]:
        selectors = super().selectors()
        selectors |= {
            key: selectors[name]
            for key in migration_catalog()
            if (name := v2_rule_name(key)) in selectors
        }
        return selectors | {
            v3_rule_name(name): selectors[name]
            for name in V2_NAMES.values()
            if v3_rule_name(name) not in MERGED_NAMES and name in selectors
        }

    def lookup(self, code_or_name: str) -> RuleContract | None:
        previous = v2_rule_names(code_or_name)
        if len(previous) == 1:
            return super().lookup(previous[0])
        return super().lookup(v2_rule_name(code_or_name))

    def matching_codes(self, selector: str) -> tuple[str, ...]:
        previous = v2_rule_names(selector)
        if len(previous) > 1:
            return tuple(rule.code for rule in self.rules if rule.name in previous)
        return super().matching_codes(selector)

    def family_codes(self, selector: str) -> tuple[str, ...] | None:
        prefix = selector.lower().removesuffix("/") + "/"
        return (
            tuple(rule.code for rule in self.rules if rule.name.startswith(prefix))
            or None
        )
