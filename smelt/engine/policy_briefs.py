from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, cast

from smelt.config.models import LIMIT_RULES, POLICY_OPTIONS
from smelt.config.patterns import path_matches
from smelt.rules.registry import build_rule_set

from .rules.settings import RuleSettings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.analysis.context import AnalysisContext
    from smelt.analysis.contracts import PolicyOption
    from smelt.config import LoadedConfig
    from smelt.diagnostics.violation import Category
    from smelt.model import ModuleInfo
    from smelt.rules.base import RuleContract, RuleSet

_TEST_SOURCE_RULES = frozenset(
    {
        "api/excess-package-import-paths",
        "api/forbidden-module-import",
        "api/prefer-facade-import",
        "layout/forbidden-comment",
        "layout/forbidden-docstring",
        "layout/forbidden-nested-class",
        "layout/import-style-convention",
        "meta/missing-tool-suppression-reason",
    }
)


@dataclass(frozen=True, slots=True)
class PolicyOrigin:
    key: str
    source: str
    reason: str | None = None

    def to_json(self) -> dict[str, str | None]:
        return {"key": self.key, "source": self.source, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class StyleOption:
    value: object
    origin: PolicyOrigin

    def to_json(self) -> dict[str, Any]:
        return {"value": self.value, **self.origin.to_json()}


@dataclass(frozen=True, slots=True)
class RuleActivation:
    mode: Literal["rules", "policy", "baseline"]
    origin: PolicyOrigin | None = None
    description: str | None = None

    def to_json(self) -> dict[str, str | None]:
        data: dict[str, str | None] = {"activation": self.mode}
        if self.origin is not None:
            data.update(self.origin.to_json())
        if self.description is not None:
            data["description"] = self.description
        return data


@dataclass(frozen=True, slots=True)
class RuleDetail:
    state: str
    scope: str
    family: Category
    activation: RuleActivation

    @property
    def reason(self) -> str | None:
        origin = self.activation.origin
        return origin.reason if origin is not None else None

    def to_json(self) -> dict[str, str | None]:
        return {
            "state": self.state,
            "scope": self.scope,
            "family": self.family.value,
            **self.activation.to_json(),
        }


@dataclass(frozen=True, slots=True)
class LayerAssignment:
    key: str
    source: str
    prefix: str
    inherited: bool

    def to_json(self) -> dict[str, str | bool]:
        return {
            "key": self.key,
            "source": self.source,
            "prefix": self.prefix,
            "inherited": self.inherited,
        }


def style_brief(
    ctx: AnalysisContext, module: str | None, loaded: LoadedConfig
) -> dict[str, StyleOption]:
    settings: dict[str, StyleOption] = {}
    for name in POLICY_OPTIONS:
        contract = ctx.contracts.policy_for(module or "", cast("PolicyOption", name))
        if contract is None:
            continue
        spec = contract.spec
        location = _option_location(spec.style_location or "style", name)
        value = spec.model_dump(mode="json", include={name}, by_alias=True)[name]
        reason = spec.reasons.get(name)
        settings[name] = StyleOption(
            value["value"] if reason is not None else value,
            PolicyOrigin(location, policy_source(loaded, location), reason),
        )
    return settings


def rule_brief(
    ctx: AnalysisContext,
    loaded: LoadedConfig,
    *,
    module: str | None,
    path: str | None,
    style: Mapping[str, StyleOption],
) -> tuple[dict[str, str], dict[str, RuleDetail]]:
    rules = build_rule_set(loaded, lazy=True)
    policy = RuleSettings(rules, loaded)
    states: dict[str, str] = {}
    details: dict[str, RuleDetail] = {}
    applicable = list(rules.rules)
    if module is None and path and ctx.files.is_test_path(path):
        applicable = _rules_for_test_file(ctx, rules, path)
    for rule in applicable:
        decision = policy.decision(rule, ctx, module, path=path)
        state = "on" if decision.enabled else "off"
        states[rule.name] = state
        if not decision.enabled and decision.location is None:
            continue
        if decision.location:
            origin = PolicyOrigin(
                decision.location,
                policy_source(loaded, decision.location, source=decision.source),
                decision.reason,
            )
            activation = RuleActivation("rules", origin)
        else:
            activation = _activation(
                rule, loaded, style=style, member=ctx.workspace.member_for_path(path)
            )
        details[rule.name] = RuleDetail(
            state, getattr(rule, "scope", "source"), rule.category, activation
        )
    return states, details


def layer_assignment(
    info: ModuleInfo | None, loaded: LoadedConfig, architecture_key: str
) -> LayerAssignment | None:
    if info is None or info.layer_binding is None:
        return None
    binding = info.layer_binding
    key = f"{architecture_key}.{binding.key}"
    if key not in loaded.origins:
        for section, setting in (
            ("feature_paths.", "features.layer_paths"),
            ("layer_modules.", "layer_root"),
        ):
            fallback = f"{architecture_key}.{setting}"
            if binding.key.startswith(section) and fallback in loaded.origins:
                key = fallback
                break
    return LayerAssignment(
        key,
        policy_source(loaded, key),
        binding.prefix,
        inherited=binding.prefix != info.name,
    )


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
    ignored: set[str] = set()
    for entry in ctx.config.ignore:
        if any(path_matches(pattern, path) for pattern in entry.paths):
            ignored.update(rules.matching_codes(entry.rule))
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


def _activation(
    rule: RuleContract,
    loaded: LoadedConfig,
    *,
    style: Mapping[str, StyleOption],
    member: str | None,
) -> RuleActivation:
    activation = getattr(rule, "activation", None)
    if rule.enabled_by_default or activation is None:
        return RuleActivation("baseline")
    if (option := style.get(activation.option)) is not None:
        return RuleActivation("policy", option.origin)
    for pattern in rule.config:
        key = pattern.split("<", maxsplit=1)[0].rstrip(".")
        if member and member != "." and getattr(rule, "architecture_scoped", False):
            key = f"members.{member}.{key}"
        if key in loaded.origins:
            origin = PolicyOrigin(key, policy_source(loaded, key))
            return RuleActivation("policy", origin)
    return RuleActivation("policy", description=activation.description)
