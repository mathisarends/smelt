from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.diagnostics.violation import RuleDomain

if TYPE_CHECKING:
    from pydantic import JsonValue

    from smelt.config.documents import JsonObject
    from smelt.rules.base import RuleSet


def domain_view(data: JsonObject, domain: RuleDomain, *, rules: RuleSet) -> JsonObject:
    sections = (
        ("architecture",) if domain == RuleDomain.ARCHITECTURE else ("tests", "docs")
    )
    result = {key: data[key] for key in ("version", *sections) if key in data}
    overrides = data.get("overrides")
    if isinstance(overrides, dict):
        scoped: JsonObject = {}
        for name, row in overrides.items():
            if isinstance(row, dict) and (entries := _domain_rules(row, rules)):
                scoped[name] = {"match": row["match"], "rules": entries}
        if scoped:
            result["overrides"] = scoped
    result["rules"] = _domain_rules(data, rules)
    ignores = data.get("ignore")
    if isinstance(ignores, list):
        included: list[JsonValue] = [
            entry
            for entry in ignores
            if isinstance(entry, dict) and rules.matching_codes(str(entry.get("rule")))
        ]
        if included:
            result["ignore"] = included
    return result


def _domain_rules(scope: JsonObject, rules: RuleSet) -> JsonObject:
    entries = scope.get("rules")
    if not isinstance(entries, dict):
        return {}
    names = {rule.code: rule.name for rule in rules.rules}
    selected: JsonObject = {}
    for selector, value in entries.items():
        for code in rules.matching_codes(selector):
            name = names[code]
            selected[name] = entries.get(name, value)
    return selected
