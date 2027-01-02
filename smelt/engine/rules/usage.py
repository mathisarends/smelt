from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from smelt.config.models import LIMIT_RULES, POLICY_DEFAULTS
from smelt.config.rule_options import RULE_OPTIONS
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.report import RuleActivation, RuleMeta
from smelt.diagnostics.violation import docs_url

if TYPE_CHECKING:
    from smelt.rules.activation import PolicyActivation
    from smelt.rules.base import RuleContract

LIMIT_OPTIONS = {code: option for option, code in LIMIT_RULES.items()}

type RuleState = Literal["on", "scoped", "off", "needs policy"]


@dataclass(frozen=True, slots=True)
class RuleStatus:
    state: RuleState

    def to_json(self) -> dict[str, str]:
        return {"status": self.state}


@dataclass(frozen=True, slots=True)
class RuleUsage:
    enable: str
    options: tuple[str, ...]
    requires: str | None


def rule_usage(rule: RuleContract, *, legacy: bool = False) -> RuleUsage:
    options = []
    if (option := LIMIT_OPTIONS.get(rule.code)) is not None:
        default = getattr(POLICY_DEFAULTS, option, None)
        options.append(
            f"max (default {default})" if default is not None else "max (required)"
        )
        enable = f"rules: {{{rule.name}: {{max: {default if default is not None else '<n>'}}}}}"
    else:
        enable = f"rules: {{{rule.name}: on}}"
    if rule.enabled_by_default:
        enable = f"on by default; turn it off with rules: {{{rule.name}: off}}"
    if rule.name == "modeling/prefer-domain-exception":
        enable = (
            "rules: {modeling/prefer-domain-exception: {base: app.errors.AppError}}"
        )
    elif rule.name == "modeling/prefer-project-base-class":
        enable = "rules: {modeling/prefer-project-base-class: {bases: {pydantic.BaseModel: app.Model}}}"
    options.extend(key for key in rule.config if key != "rules")
    activation = getattr(rule, "activation", None)
    if activation and activation.keys and not activation.required:
        enable = f"set {' or '.join(activation.keys)}; without it, {enable}"
    requires = (
        activation.description
        if activation and requires_policy(rule, legacy=legacy)
        else None
    )
    return RuleUsage(enable, tuple(options), requires)


def catalog_status(rule: RuleContract) -> RuleStatus:
    if rule.enabled_by_default:
        return RuleStatus("on")
    return RuleStatus("needs policy" if requires_policy(rule) else "off")


def rule_meta(rule: RuleContract) -> RuleMeta:
    default = rule.enabled_by_default
    activation = getattr(rule, "activation", None)
    if default:
        mode = "default"
        description = "Enabled by default."
    elif activation and requires_policy(rule):
        mode = "policy"
        description = _enabled_when(activation)
    elif activation and activation.keys and not activation.required:
        mode = "explicit"
        description = f"{_enabled_when(activation)} Without it, enable with rules: {{{rule.name}: on}}."
    elif rule.name in RULE_OPTIONS or activation:
        mode = "explicit"
        description = f"Enable with rules: {{{rule.name}: on}}."
    else:
        mode = "explicit"
        description = "Enable by rule setting or --select."
    requires = sorted(index.value for index in rule.requires)
    return RuleMeta(
        code=rule.code,
        name=rule.name,
        category=rule.category,
        domain=rule.domain,
        integration=rule.integration,
        import_roots=tuple(sorted(rule.import_roots)),
        enabled_by_default=default,
        summary=rule.summary,
        docs_url=docs_url(rule.code),
        requires=tuple(requires),
        config=rule.config,
        activation=RuleActivation(mode, description),
        scope=getattr(rule, "scope", "source"),
        fix=getattr(rule, "fix_availability", FixAvailability.NONE),
    )


def requires_policy(rule: RuleContract, *, legacy: bool = False) -> bool:
    activation = getattr(rule, "activation", None)
    spec = RULE_OPTIONS.get(rule.name)
    if not legacy and spec and spec.defaults:
        return False
    return bool(activation and activation.required)


def _enabled_when(activation: PolicyActivation) -> str:
    policy = activation.description
    return f"Enabled when {policy[0].lower()}{policy[1:]}"
