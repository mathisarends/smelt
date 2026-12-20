from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.errors import InvalidOptionError
from smelt.config.errors import ConfigError, ConfigIssue, did_you_mean
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.report import RuleActivation, RuleMeta, SkippedRule
from smelt.diagnostics.violation import Severity, docs_url
from smelt.engine.rule_settings import RuleSettings
from smelt.rules.renames import retired_hint

if TYPE_CHECKING:
    from smelt.config.loader import LoadedConfig
    from smelt.rules.activation import PolicyActivation
    from smelt.rules.base import RuleContract, RuleSet


def active_rules(
    rules: RuleSet,
    loaded: LoadedConfig,
    *,
    select: tuple[str, ...] = (),
    ignore: tuple[str, ...] = (),
) -> list[tuple[RuleContract, Severity]]:
    policy = RuleSettings(rules, loaded)
    known = {rule.code for rule in rules.rules}
    normalized: dict[str, tuple[str, ...]] = {}
    for key, given in (("select", select), ("ignore", ignore)):
        selectors: list[str] = []
        for prefix in given:
            matches = rules.matching_codes(prefix)
            if not matches:
                msg = (
                    f'unknown rule selector "{prefix}" for --{key}{retired_hint(prefix, {}) or did_you_mean(prefix, sorted(known))}; '
                    "`smelt rules --all` lists valid names"
                )
                raise InvalidOptionError(msg, option=f"--{key}", value=prefix)
            selectors.extend(matches)
        normalized[key] = tuple(selectors)
    select, ignore = normalized["select"], normalized["ignore"]

    active: list[tuple[RuleContract, Severity]] = []
    for rule in rules.rules:
        setting = policy.global_value(rule)
        if rule.code == _COVERAGE and loaded.config.strict_coverage:
            _validate_strict_coverage(loaded, ignore, setting)
            active.append((rule, Severity.ERROR))
            continue
        explicitly_selected = rule.code in select
        package_enabled = policy.has_package_activation(rule.code)
        if setting == "off" and not package_enabled:
            continue
        if setting is not None and setting != "off":
            severity = Severity(setting)
        elif explicitly_selected or package_enabled:
            severity = rule.default_severity
        else:
            continue
        if select and not explicitly_selected:
            continue
        if rule.code in ignore:
            continue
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
    return tuple(code for prefix in prefixes for code in rules.matching_codes(prefix))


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
        summary=rule.explain().summary,
        docs_url=docs_url(rule.code),
        requires=tuple(requires),
        config=rule.explain().config,
        activation=RuleActivation(mode, description),
        scope=getattr(rule, "scope", "source"),
        fix=getattr(rule, "fix_availability", FixAvailability.NONE),
    )


_COVERAGE = "architecture/uncovered-source"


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
