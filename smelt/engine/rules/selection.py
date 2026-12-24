from __future__ import annotations

from itertools import chain
from typing import TYPE_CHECKING

from smelt.analysis.errors import InvalidOptionError
from smelt.config.errors import ConfigError, ConfigIssue, did_you_mean
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.report import RuleActivation, RuleMeta, SkippedRule
from smelt.diagnostics.violation import Severity, docs_url
from smelt.rules.renames import retired_hint

from .settings import RuleSettings

if TYPE_CHECKING:
    from smelt.config import LoadedConfig
    from smelt.rules.activation import PolicyActivation
    from smelt.rules.base import RuleContract, RuleSet


_COVERAGE = "architecture/uncovered-source"


def active_rules(
    rules: RuleSet,
    loaded: LoadedConfig,
    *,
    select: tuple[str, ...] = (),
    ignore: tuple[str, ...] = (),
) -> list[tuple[RuleContract, Severity]]:
    settings = RuleSettings(rules, loaded)
    selected = _matching_codes(rules, select, option="--select")
    ignored = _matching_codes(rules, ignore, option="--ignore")
    active: list[tuple[RuleContract, Severity]] = []
    for rule in rules.rules:
        if rule.code == _COVERAGE and loaded.config.strict_coverage:
            _validate_strict_coverage(loaded, ignored, settings.global_value(rule))
            active.append((rule, Severity.ERROR))
            continue
        if rule.code in ignored or (selected and rule.code not in selected):
            continue
        severity = _active_severity(rule, settings, selected=bool(selected))
        if severity is not None:
            active.append((rule, severity))
    return active


def skipped_rule(
    settings: RuleSettings,
    select: tuple[str, ...],
    active: list[tuple[RuleContract, Severity]],
) -> SkippedRule | None:
    codes = set(selected_codes(settings.rules, select))
    if len(codes) != 1:
        return None
    code = codes.pop()
    rule = settings.rules.by_code(code)
    if rule is None:
        return None
    if not any(item.code == code for item, _level in active):
        return SkippedRule(
            code, "disabled" if settings.global_value(rule) == "off" else "ignored"
        )
    if settings.status(rule).state == "needs policy":
        return SkippedRule(code, "missing_policy")
    return None


def selected_codes(rules: RuleSet, prefixes: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(chain.from_iterable(map(rules.matching_codes, prefixes)))


def rule_meta(rule: RuleContract) -> RuleMeta:
    default = bool(getattr(rule, "enabled_by_default", False))
    activation = getattr(rule, "activation", None)
    if default:
        mode = "default"
        description = "Enabled by default."
    elif activation:
        mode = "policy"
        description = _policy_description(activation)
    else:
        mode = "explicit"
        description = "Enable by rule setting or --select."
    requires = sorted(index.value for index in rule.requires)
    return RuleMeta(
        code=rule.code,
        name=rule.name,
        category=rule.category,
        integration=rule.integration,
        import_roots=tuple(sorted(rule.import_roots)),
        default_severity=rule.default_severity,
        enabled_by_default=default,
        summary=rule.summary,
        docs_url=docs_url(rule.code),
        requires=tuple(requires),
        config=rule.config,
        activation=RuleActivation(mode, description),
        scope=getattr(rule, "scope", "source"),
        fix=getattr(rule, "fix_availability", FixAvailability.NONE),
    )


def _matching_codes(
    rules: RuleSet, selectors: tuple[str, ...], *, option: str
) -> tuple[str, ...]:
    codes: list[str] = []
    for selector in selectors:
        matches = rules.matching_codes(selector)
        if not matches:
            known = sorted(rule.code for rule in rules.rules)
            msg = (
                f'unknown rule selector "{selector}" for {option}{retired_hint(selector, {}) or did_you_mean(selector, known)}; '
                "`smelt rules --all` lists valid names"
            )
            raise InvalidOptionError(msg, option=option, value=selector)
        codes.extend(matches)
    return tuple(codes)


def _active_severity(
    rule: RuleContract, settings: RuleSettings, *, selected: bool
) -> Severity | None:
    setting = settings.global_value(rule)
    if setting is not None and setting != "off":
        return Severity(setting)
    if settings.has_package_activation(rule.code) or (selected and setting is None):
        return rule.default_severity
    return None


def _validate_strict_coverage(
    loaded: LoadedConfig, ignore: tuple[str, ...], setting: str | None
) -> None:
    if setting is not None and setting != "error":
        raise ConfigError(
            [
                ConfigIssue(
                    f"rules.{_COVERAGE}",
                    "strict coverage must remain an error; use reasoned project.exclude entries instead",
                )
            ],
            loaded.path.name,
        )
    if _COVERAGE in ignore:
        raise InvalidOptionError(
            "--ignore cannot disable strict coverage; use reasoned project.exclude entries instead",
            option="--ignore",
            value=",".join(ignore),
        )


def _policy_description(activation: PolicyActivation) -> str:
    policy = activation.description[0].lower() + activation.description[1:]
    if activation.required:
        return f"Enabled when {policy}"
    return (
        f"Enabled when {policy} "
        "Enable by rule setting or --select to check the built-in default."
    )
