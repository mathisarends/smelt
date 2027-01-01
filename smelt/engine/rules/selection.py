from __future__ import annotations

from itertools import chain
from typing import TYPE_CHECKING

from smelt.analysis.errors import InvalidOptionError
from smelt.config import ConfigError, ConfigIssue
from smelt.diagnostics.report import SkippedRule
from smelt.rules.renames import selector_hint

from .settings import RuleSettings

if TYPE_CHECKING:
    from smelt.config import LoadedConfig
    from smelt.diagnostics.violation import RuleDomain
    from smelt.rules.base import RuleContract, RuleSet


_COVERAGE = "architecture/uncovered-source"


def active_rules(
    rules: RuleSet,
    loaded: LoadedConfig,
    *,
    select: tuple[str, ...] = (),
    domain: RuleDomain | None = None,
) -> list[RuleContract]:
    settings = RuleSettings(rules, loaded)
    scoped = rules.checked_in(domain)
    selected = _matching_codes(scoped, select)
    active: list[RuleContract] = []
    for rule in scoped.rules:
        if rule.code == _COVERAGE and loaded.config.strict_coverage:
            _validate_strict_coverage(loaded, settings.global_value(rule))
            active.append(rule)
            continue
        if selected and rule.code not in selected:
            continue
        setting = settings.global_value(rule)
        requested = bool(selected) and setting is None
        if setting == "on" or settings.has_package_activation(rule.code) or requested:
            active.append(rule)
    return active


def skipped_rule(
    settings: RuleSettings,
    select: tuple[str, ...],
    active: list[RuleContract],
    *,
    domain: RuleDomain | None = None,
) -> SkippedRule | None:
    codes = set(selected_codes(settings.rules.checked_in(domain), select))
    if len(codes) != 1:
        return None
    code = codes.pop()
    rule = settings.rules.by_code(code)
    if rule is None:
        return None
    if not any(item.code == code for item in active):
        return SkippedRule(code, "disabled")
    if settings.missing_policy(rule):
        return SkippedRule(code, "missing_policy")
    return None


def selected_codes(rules: RuleSet, prefixes: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(chain.from_iterable(map(rules.matching_codes, prefixes)))


def _matching_codes(rules: RuleSet, selectors: tuple[str, ...]) -> tuple[str, ...]:
    codes: list[str] = []
    for selector in selectors:
        matches = rules.matching_codes(selector)
        if not matches:
            known = sorted(rule.code for rule in rules.rules)
            msg = (
                f'unknown rule selector "{selector}" for --select{selector_hint(selector, known)}; '
                "`smelt rules --all` lists valid names"
            )
            raise InvalidOptionError(msg, option="--select", value=selector)
        codes.extend(matches)
    return tuple(codes)


def _validate_strict_coverage(loaded: LoadedConfig, setting: str | None) -> None:
    if setting == "off":
        raise ConfigError(
            [
                ConfigIssue(
                    f"rules.{_COVERAGE}",
                    "strict coverage must stay on; use reasoned project.exclude entries instead",
                )
            ],
            loaded.path.name,
        )
