from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from smelt.config.models import LIMIT_RULES, POLICY_OPTIONS
from smelt.config.patterns import path_matches
from smelt.engine.rule_settings import RuleSettings
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.analysis.contracts import PolicyOption
    from smelt.config.loader import LoadedConfig
    from smelt.model import ModuleInfo
    from smelt.rules.base import RuleContract, RuleSet

_TEST_SOURCE_RULES = frozenset(
    {
        "api/excess-package-import-paths",
        "api/forbidden-module-import",
        "api/prefer-facade-import",
        "layout/forbidden-comment",
        "layout/forbidden-docstring",
        "meta/missing-tool-suppression-reason",
    }
)


def style_brief(
    ctx: AnalysisContext, module: str | None, loaded: LoadedConfig
) -> dict[str, dict[str, Any]]:
    settings: dict[str, dict[str, Any]] = {}
    for name in POLICY_OPTIONS:
        contract = ctx.contracts.policy_for(module or "", cast("PolicyOption", name))
        if contract is None:
            continue
        spec = contract.spec
        location = _option_location(spec.style_location or "style", name)
        value = spec.model_dump(mode="json", include={name}, by_alias=True)[name]
        reason = spec.reasons.get(name)
        settings[name] = {
            "value": value["value"] if reason is not None else value,
            "key": location,
            "source": policy_source(loaded, location),
            "reason": reason,
        }
    return settings


def rule_brief(
    ctx: AnalysisContext,
    loaded: LoadedConfig,
    *,
    module: str | None,
    path: str | None,
    style: dict[str, dict[str, Any]],
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    rules = build_rule_set(loaded, lazy=True)
    policy = RuleSettings(rules, loaded)
    severities: dict[str, str] = {}
    details: dict[str, dict[str, Any]] = {}
    applicable = rules.rules
    if module is None and path and ctx.files.is_test_path(path):
        applicable = _rules_for_test_file(ctx, rules, path)
    for rule in applicable:
        decision = policy.decision(rule, ctx, module, path=path)
        severity = decision.severity.value if decision.severity else "off"
        severities[rule.name] = severity
        if decision.severity is None and decision.location is None:
            continue
        entry: dict[str, Any] = {
            "severity": severity,
            "scope": getattr(rule, "scope", "source"),
            "family": rule.category.value,
        }
        if decision.location:
            entry.update(
                key=decision.location,
                source=policy_source(loaded, decision.location, source=decision.source),
                reason=decision.reason,
                activation="rules",
            )
        else:
            entry.update(
                _activation_brief(
                    rule,
                    loaded,
                    style=style,
                    member=ctx.workspace.member_for_path(path),
                )
            )
        details[rule.name] = entry
    return severities, details


def layer_assignment(
    info: ModuleInfo | None, loaded: LoadedConfig, architecture_key: str
) -> dict[str, str | bool] | None:
    if info is None or info.layer_binding is None:
        return None
    binding = info.layer_binding
    key = f"{architecture_key}.{binding.key}"
    return {
        "key": key,
        "source": policy_source(loaded, key),
        "prefix": binding.prefix,
        "inherited": binding.prefix != info.name,
    }


def policy_source(
    loaded: LoadedConfig, location: str, *, source: str | None = None
) -> str:
    return loaded.display_source(
        source if source is not None else loaded.source_for(location)
    )


def _rules_for_test_file(
    ctx: AnalysisContext, rules: RuleSet, path: str
) -> list[RuleContract]:
    if any(
        path_matches(pattern, path) for pattern in ctx.config.project.exclude_patterns
    ):
        return []
    ignored = {
        code
        for entry in ctx.config.ignore
        if any(path_matches(pattern, path) for pattern in entry.paths)
        for code in rules.matching_codes(entry.rule)
    }
    if path.endswith("/__init__.py"):
        ignored.add("api/prefer-facade-import")
    support = ctx.files.is_test_support(path)
    return [
        rule
        for rule in rules.rules
        if rule.code not in ignored
        and (
            rule.code in _TEST_SOURCE_RULES
            or (not support and getattr(rule, "scope", "source") == "test")
        )
    ]


def _option_location(style: str, option: str) -> str:
    if option not in LIMIT_RULES:
        return f"{style}.{option}"
    entry = f"rules.{LIMIT_RULES[option]}.max"
    if style == "style":
        return entry
    if style.startswith("members.") and style.endswith(".style"):
        return f"{style.removesuffix('.style')}.{entry}"
    return f"{style}.{entry}"


def _activation_brief(
    rule: RuleContract,
    loaded: LoadedConfig,
    *,
    style: dict[str, dict[str, Any]],
    member: str | None,
) -> dict[str, Any]:
    activation = getattr(rule, "activation", None)
    if getattr(rule, "enabled_by_default", False) or activation is None:
        return {"activation": "baseline"}
    if (option := style.get(activation.option)) is not None:
        return {
            "activation": "policy",
            "key": option["key"],
            "source": option["source"],
            "reason": option["reason"],
        }
    for pattern in rule.config:
        key = pattern.split("<", maxsplit=1)[0].rstrip(".")
        if member and member != "." and getattr(rule, "architecture_scoped", False):
            key = f"members.{member}.{key}"
        if key in loaded.origins:
            return {
                "activation": "policy",
                "key": key,
                "source": policy_source(loaded, key),
            }
    return {"activation": "policy", "description": activation.description}
