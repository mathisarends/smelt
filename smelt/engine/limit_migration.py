from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from ruamel.yaml.comments import CommentedMap

from smelt.config.errors import ConfigError, ConfigIssue
from smelt.config.models import ALL_RULES, LIMIT_RULES

from .policy_document import append_entry, child_mapping

if TYPE_CHECKING:
    from smelt.rules.base import RuleContract, RuleSet

_LEGACY_LIMIT_DEFAULTS = {
    "tests/excess-patches": "error",
    "docs/excess-instruction-words": "error",
    "complexity/excess-positional-parameters": "warning",
}
_LEVELS = ("off", "hint", "warning", "error")


class _LimitScope(NamedTuple):
    location: str
    options: Any
    owner: CommentedMap


def migrate_limits(
    root: CommentedMap,
    catalog: RuleSet,
    notes: list[str],
    *,
    inherited_rules: frozenset[str],
) -> None:
    for location, options, owner in _limit_scopes(root):
        if not isinstance(options, CommentedMap):
            continue
        configured = inherited_rules | configured_rules(root.get("rules"), catalog)
        for option, key in LIMIT_RULES.items():
            if option not in options:
                continue
            value = options.pop(option)
            rules = child_mapping(owner, "rules")
            if key in rules:
                _set_max(rules, key, value)
            else:
                severity = None
                if key not in configured:
                    rule = catalog.lookup(key)
                    severity = (
                        _limit_severity(rule, root.get("rules"), rules)
                        if rule
                        else "warning"
                    )
                append_entry(rules, key, _limit_entry(value, severity))
            prefix = "" if owner is root else f"{location}."
            notes.append(f"Moved {location}.{option} to {prefix}rules.{key}.max.")
        if not options and owner is root:
            del root[location]


def preserve_limit_caps(
    rules: CommentedMap, catalog: RuleSet, codes: frozenset[str], *, notes: list[str]
) -> None:
    pending = codes - configured_rules(rules, catalog)
    for rule in catalog.rules:
        if rule.code in pending and _limit_cap(rule, rules) is not None:
            severity = _limit_severity(rule, rules)
            key = rule.name
            if isinstance(entry := rules.get(key), dict):
                entry["severity"] = severity
            else:
                append_entry(rules, key, severity)
            notes.append(
                f"Preserved {rule.name} severity {severity} from a broad selector."
            )


def configured_rules(settings: Any, catalog: RuleSet) -> set[str]:
    if not isinstance(settings, dict):
        return set()
    configured: set[str] = set()
    for key, value in settings.items():
        severity = value.get("severity") if isinstance(value, dict) else value
        rule = catalog.lookup(key) if isinstance(key, str) else None
        if severity is not None and rule is not None:
            configured.add(rule.code)
    return configured


def severity_rank(setting: Any, default: str) -> int:
    value = setting.get("severity") if isinstance(setting, dict) else setting
    if value == "on":
        value = default
    if value not in _LEVELS:
        raise ConfigError(
            [ConfigIssue("rules", f"cannot merge unknown severity {value!r}")]
        )
    return _LEVELS.index(value)


def _limit_scopes(root: CommentedMap) -> list[_LimitScope]:
    style = root.get("style")
    scopes = [
        _LimitScope("style", style, root),
        _LimitScope("tests", root.get("tests"), root),
    ]
    if isinstance(style, CommentedMap) and isinstance(
        overrides := style.get("overrides"), CommentedMap
    ):
        scopes.extend(
            _LimitScope(f"style.overrides.{name}", policy, policy)
            for name, policy in overrides.items()
            if isinstance(policy, CommentedMap)
        )
    return scopes


def _limit_entry(value: object, severity: str | None) -> CommentedMap:
    entry = CommentedMap()
    if severity is not None:
        entry["severity"] = severity
    if isinstance(value, dict) and "value" in value:
        entry["max"] = value["value"]
        if value.get("reason") is not None:
            entry["reason"] = value["reason"]
    else:
        entry["max"] = value
    entry.fa.set_flow_style()
    return entry


def _set_max(rules: CommentedMap, key: str, value: object) -> None:
    if isinstance(value, dict) and "value" in value:
        value = value["value"]
    if isinstance(current := rules[key], dict):
        current["max"] = value
        return
    entry = CommentedMap([("severity", current), ("max", value)])
    entry.fa.set_flow_style()
    rules[key] = entry


def _limit_severity(rule: RuleContract, *layers: object) -> str:
    default = _LEGACY_LIMIT_DEFAULTS.get(rule.name, "hint")
    rank = severity_rank(default, default)
    for settings in layers:
        if not isinstance(settings, dict):
            continue
        cap = _limit_cap(rule, settings)
        if cap is not None:
            rank = min(rank, severity_rank(cap, default))
    return _LEVELS[rank]


def _limit_cap(rule: RuleContract, rules: dict[str, object]) -> object:
    return rules.get(rule.category.value, rules.get(ALL_RULES))
