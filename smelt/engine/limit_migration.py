"""Move legacy max_* options into the max of their rule entries."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from ruamel.yaml.comments import CommentedMap

from smelt.config.errors import ConfigError, ConfigIssue
from smelt.config.models import ALL_RULES, LIMIT_RULES
from smelt.engine.policy_document import append_entry, child_mapping

if TYPE_CHECKING:
    from smelt.rules.base import RuleContract, RuleSet

_LEVELS = ("off", "hint", "warning", "error")


class _LimitScope(NamedTuple):
    """Where limit options are read and the mapping whose rules receive them."""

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
    """Move each max_* option into the max of its rule entry in the same scope."""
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
    for location, options, owner in scopes:
        if not isinstance(options, CommentedMap):
            continue
        configured = inherited_rules | configured_rules(root.get("rules"), catalog)
        for option, key in LIMIT_RULES.items():
            if option not in options:
                continue
            value = options.pop(option)
            reason = None
            if isinstance(value, dict) and "value" in value:
                value, reason = value["value"], value.get("reason")
            rules = child_mapping(owner, "rules")
            if key not in rules:
                entry = CommentedMap()
                # An inherited severity, including off, still governs a local limit.
                if key not in configured:
                    rule = catalog.lookup(key)
                    entry["severity"] = (
                        _limitseverity_rank(rule, root.get("rules"), rules)
                        if rule
                        else "warning"
                    )
                entry["max"] = value
                if reason is not None:
                    entry["reason"] = reason
                entry.fa.set_flow_style()
                append_entry(rules, key, entry)
            elif isinstance(current := rules[key], dict):
                current["max"] = value
            else:
                entry = CommentedMap([("severity", current), ("max", value)])
                entry.fa.set_flow_style()
                rules[key] = entry
            prefix = "" if owner is root else f"{location}."
            notes.append(f"Moved {location}.{option} to {prefix}rules.{key}.max.")
        if not options and owner is root:
            del root[location]


def preserve_limit_caps(
    rules: CommentedMap, catalog: RuleSet, codes: frozenset[str], *, notes: list[str]
) -> None:
    """Name an implicit rule in the base where a cap first applied to it."""
    pending = codes - configured_rules(rules, catalog)
    for rule in catalog.rules:
        if rule.code in pending and _limit_cap(rule, rules) is not None:
            severity = _limitseverity_rank(rule, rules)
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
    return {
        rule.code
        for key, value in settings.items()
        if (value.get("severity") if isinstance(value, dict) else value) is not None
        if isinstance(key, str) and (rule := catalog.lookup(key)) is not None
    }


def severity_rank(setting: Any, default: str) -> int:
    value = setting.get("severity") if isinstance(setting, dict) else setting
    if value == "on":
        value = default
    if value not in _LEVELS:
        raise ConfigError(
            [ConfigIssue("rules", f"cannot merge unknown severity {value!r}")]
        )
    return _LEVELS.index(value)


def _limitseverity_rank(rule: RuleContract, *layers: object) -> str:
    """Keep the caps that applied before the limit's rule was named."""
    default = rule.default_severity.value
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
