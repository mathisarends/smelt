from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import chain, product, zip_longest
from operator import attrgetter
from typing import TYPE_CHECKING, Literal, NamedTuple

from smelt.config import ConfigError, ConfigIssue
from smelt.config.models import (
    ALL_RULES,
    LIMIT_RULES,
    POLICY_DEFAULTS,
    RULE_PARAMETERS,
    RuleOverride,
)
from smelt.config.patterns import module_matches, module_prefixes
from smelt.config.workspace import architecture_scopes
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.renames import selector_hint

from .dormant import DormantRule, missing_policies

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from smelt.analysis.context import AnalysisContext
    from smelt.config import LoadedConfig
    from smelt.config.documents import JsonObject
    from smelt.config.models import RuleSetting
    from smelt.rules.base import RuleContract, RuleSet

_STRICT_COVERAGE = "architecture/uncovered-source"
_RANK = {"off": 0, "hint": 1, "warning": 2, "error": 3}
_MINIMUM_MAX = {
    "complexity/excess-boolean-terms": 1,
    "complexity/excess-branch-statements": 1,
    "complexity/excess-comprehension-steps": 1,
    "layout/excess-module-name-parts": 1,
}
_ROOT_LIMITS = frozenset(
    LIMIT_RULES[option]
    for option in (
        "max_patches_per_test",
        "max_uncovered_facade_callers",
        "max_instruction_words",
        "max_paragraph_words",
    )
)
_LIMIT_OPTIONS = {code: option for option, code in LIMIT_RULES.items()}


@dataclass(frozen=True, slots=True)
class _Setting:
    selector: str
    value: str
    broad: bool
    location: str
    reason: str | None
    source: str | None

    @property
    def enables(self) -> bool:
        return not self.broad and self.value != "off"

    def apply(self, inherited: str | None) -> str | None:
        if not self.broad or self.value == "off":
            return self.value
        if inherited is None:
            return None
        return min(inherited, self.value, key=_RANK.__getitem__)


class _BroadSetting(NamedTuple):
    setting: _Setting
    codes: Iterable[str]


class _RuleScope(NamedTuple):
    location: str
    rules: Mapping[str, RuleSetting]
    pattern: str | None = None


type RuleState = Literal["on", "scoped", "off", "needs policy"]


@dataclass(frozen=True, slots=True)
class RuleStatus:
    state: RuleState
    severity: str | None = None

    def summary(self) -> str:
        return f"{self.state} ({self.severity})" if self.severity else self.state

    def to_json(self) -> dict[str, str | None]:
        return {"status": self.state, "severity": self.severity}


type ActivationSource = Literal["default", "policy", "base", "project"]


@dataclass(frozen=True, slots=True)
class RuleOrigin:
    source: ActivationSource
    key: str | None = None
    file: str | None = None

    def to_json(self) -> dict[str, str]:
        fields = {"source": self.source, "key": self.key, "file": self.file}
        return {name: value for name, value in fields.items() if value is not None}


@dataclass(frozen=True, slots=True)
class ProjectOption:
    key: str
    value: object


@dataclass(frozen=True, slots=True)
class RuleUsage:
    enable: str
    options: tuple[str, ...]
    requires: str | None


def rule_usage(rule: RuleContract) -> RuleUsage:
    severity = rule.default_severity.value
    options = []
    if (option := _LIMIT_OPTIONS.get(rule.code)) is not None:
        default = getattr(POLICY_DEFAULTS, option, None)
        options.append(
            f"max (default {default})" if default is not None else "max (required)"
        )
        enable = f"rules: {{{rule.name}: {{severity: {severity}, max: {default if default is not None else '<n>'}}}}}"
    else:
        enable = f"rules: {{{rule.name}: {severity}}}"
    if getattr(rule, "enabled_by_default", False):
        enable = f"on by default; turn it off with rules: {{{rule.name}: off}}"
    options.extend(key for key in rule.config if key != "rules")
    activation = getattr(rule, "activation", None)
    requires = activation.description if activation and activation.required else None
    return RuleUsage(enable, tuple(options), requires)


def catalog_status(rule: RuleContract) -> RuleStatus:
    if getattr(rule, "enabled_by_default", False):
        return RuleStatus("on", rule.default_severity.value)
    activation = getattr(rule, "activation", None)
    needs = activation is not None and activation.required
    return RuleStatus("needs policy" if needs else "off")


@dataclass(frozen=True, slots=True)
class RuleDecision:
    severity: Severity | None
    location: str | None = None
    reason: str | None = None
    source: str | None = None


class RuleSettings:
    def __init__(
        self, rules: RuleSet, loaded: LoadedConfig, *, validate: bool = True
    ) -> None:
        self.config = loaded.config
        self._policies = (
            self.config,
            *(scope.config for scope in architecture_scopes(self.config)[1:]),
        )
        self.source = loaded.path.name
        self.loaded = loaded
        self.rules = rules
        self.codes = rules.selectors()
        self._defaults = {
            rule.code: rule.default_severity.value for rule in rules.rules
        }
        self._project_rules = _project_rule_codes(rules)
        self.selector_rules: dict[str, list[str]] = {}
        self.dormant: dict[str, DormantRule] = {}
        pending: list[ConfigIssue] = []
        self._layers: list[dict[str, _Setting]] = []
        self._add_root_layers(pending)
        self._packages = self._package_entries(pending)
        self._members = self._member_entries(pending)
        self._scoped_names = self._scoped_rule_names()
        self._enablements = self._declared_enablements()
        self._implied = _root_enablements(self._enablements)
        self._implied_packages = self._package_enablements()
        self._member_paths = sorted(self._members, key=len, reverse=True)
        self._base_loaded = _workspace_base(loaded)
        self._validate_settings(pending, validate=validate)

    def validate_packages(self, ctx: AnalysisContext) -> None:
        seen: dict[str, dict[str, tuple[str, bool]]] = {}
        issues: list[ConfigIssue] = []
        for contract in ctx.contracts.resolved:
            if contract.spec.override_order:
                continue
            known = seen.setdefault(contract.package, {})
            for code, setting in self._packages[contract.name].items():
                value = (setting.value, setting.broad and setting.value != "off")
                previous = known.setdefault(code, value)
                if previous != value:
                    issues.append(
                        ConfigIssue(
                            f"overrides.{contract.name}.rules",
                            f"conflicting {code} settings for {contract.package}",
                        )
                    )
        if issues:
            raise ConfigError(issues, self.source)
        self._validate_member_overrides(ctx)
        self._validate_scoped_selectors(ctx)

    def status(self, rule: RuleContract) -> RuleStatus:
        value = self.global_value(rule)
        if value not in (None, "off"):
            return RuleStatus("on", value)
        if self.has_package_activation(rule.code):
            return RuleStatus("scoped")
        if (dormant := self.dormant.get(rule.code)) is not None:
            return RuleStatus("needs policy", dormant.severity)
        activation = getattr(rule, "activation", None)
        if value is not None or activation is None:
            return RuleStatus("off")
        if activation.required and not activation.matches(self.config):
            return RuleStatus("needs policy")
        return RuleStatus("off")

    def status_origin(self, rule: RuleContract) -> str:
        value = rule.default_severity.value if self._default_enabled(rule) else None
        winner = self._deciding_setting(rule.code, value)
        display = self.loaded.display_source
        if winner is not None:
            return f"in {display(winner.source)}"
        if (dormant := self.dormant.get(rule.code)) is not None:
            return f"in {dormant.file}"
        if rule.code in self._implied:
            return f"by its policy in {display(self._policy_source(rule))}"
        if getattr(rule, "enabled_by_default", False):
            return "by default"
        return ""

    def origin(self, rule: RuleContract) -> RuleOrigin | None:
        default = bool(getattr(rule, "enabled_by_default", False))
        by_policy = not default and self._activated_by_policy(rule)
        value = rule.default_severity.value if default or by_policy else None
        winner = None
        parameters: JsonObject = {}
        for layer, (entries, source) in zip(
            self._layers, self._root_entries(), strict=True
        ):
            if (setting := layer.get(rule.code)) is not None:
                updated = setting.apply(value)
                if updated != value:
                    winner = (setting.location, setting.source)
                value = updated
            if (entry := entries.get(rule.name)) is not None:
                merged = _merged_parameters(parameters, entry)
                if merged != parameters:
                    winner = (f"rules.{rule.name}", source)
                parameters = merged
        if winner is not None:
            return self._entry_origin(*winner)
        if default:
            return RuleOrigin("default")
        return self._policy_origin(rule) if by_policy else None

    def has_package_activation(self, code: str) -> bool:
        return any(
            setting.enables
            for settings in (
                *self._implied_packages.values(),
                *self._packages.values(),
                *self._members.values(),
            )
            if (setting := settings.get(code)) is not None
        )

    def severity_for_path(
        self,
        rule: RuleContract,
        ctx: AnalysisContext,
        path: str | None,
        *,
        selected: bool = False,
    ) -> Severity | None:
        source = ctx.files.source_for_path(path) if path else None
        module = source.module if source else None
        if module is None and path:
            absolute = ctx.files.resolve_path(ctx.root / path)
            for source_root in self.config.project.source_roots:
                base = ctx.files.resolve_path(ctx.root / source_root)
                if absolute.is_relative_to(base):
                    parts = list(absolute.relative_to(base).with_suffix("").parts)
                    if parts and parts[0] in self.config.project.root_packages:
                        if parts[-1] == "__init__":
                            parts.pop()
                        module = ".".join(parts)
                        break
        return self.severity(rule, ctx, module, path=path, selected=selected)

    def severity(
        self,
        rule: RuleContract,
        ctx: AnalysisContext,
        module: str | None,
        *,
        path: str | None = None,
        selected: bool = False,
    ) -> Severity | None:
        return self.decision(rule, ctx, module, path=path, selected=selected).severity

    def decision(
        self,
        rule: RuleContract,
        ctx: AnalysisContext,
        module: str | None,
        *,
        path: str | None = None,
        selected: bool = False,
    ) -> RuleDecision:
        value = rule.default_severity.value if self._default_enabled(rule) else None
        winner = None
        for setting in self._target_settings(rule.code, ctx, module=module, path=path):
            updated = setting.apply(value)
            if not setting.broad or setting.value == "off" or updated != value:
                winner = setting
            value = updated
        if value is None and selected:
            value = rule.default_severity.value
        severity = Severity(value) if value not in (None, "off") else None
        return (
            RuleDecision(severity, winner.location, winner.reason, source=winner.source)
            if winner
            else RuleDecision(severity)
        )

    def policy_enablements(
        self,
    ) -> list[tuple[RuleContract, tuple[tuple[str, ...], ...]]]:
        return self._enablements

    def migration_severity(self, rule: RuleContract, location: tuple[str, ...]) -> str:
        default = rule.default_severity.value
        severity = self._apply_layers(rule.code, default)
        match location:
            case ("overrides", name, "rules"):
                if (setting := self._packages[name].get(rule.code)) is not None:
                    severity = setting.apply(severity)
        return severity or default

    def project_option(self, rule: RuleContract) -> ProjectOption | None:
        if self.global_value(rule) in (None, "off"):
            return None
        structure = self.config.structure
        option = _LIMIT_OPTIONS.get(rule.code)
        if option:
            source = self.config if option in _ROOT_LIMITS else structure
            limit = getattr(source, option, None)
            if limit is None:
                limit = getattr(POLICY_DEFAULTS, option, None)
            return ProjectOption("max", limit) if limit is not None else None
        activation = getattr(rule, "activation", None)
        if activation is None or not activation.option:
            return None
        name = activation.option
        style = structure.model_dump(mode="json", include={name})
        value = style.get(name)
        if value is None:
            value = getattr(POLICY_DEFAULTS, name, None)
        return ProjectOption(f"style.{name}", value) if value is not None else None

    def member_value(self, rule: RuleContract, member: str) -> str | None:
        value = self.global_value(rule)
        setting = self._members[member].get(rule.code)
        return setting.apply(value) if setting is not None else value

    def global_value(self, rule: RuleContract) -> str | None:
        default = rule.default_severity.value if self._default_enabled(rule) else None
        return self._apply_layers(rule.code, default)

    def unconfigured_codes(self) -> set[str]:
        settings = _all_settings(
            *self._layers,
            *self._members.values(),
            *self._packages.values(),
            *self._implied_packages.values(),
        )
        named = {code for code, setting in settings if not setting.broad}
        return {
            rule.code
            for rule in self.rules.rules
            if rule.code not in named | self.dormant.keys()
            and not self._default_enabled(rule)
        }

    def _add_root_layers(self, pending: list[ConfigIssue]) -> None:
        for layer, source in self._root_entries():
            entries = self._entries(
                layer,
                "rules",
                excluded=self._strict_guard(),
                source=source,
                pending=pending,
            )
            self._layers.append(entries)

    def _root_entries(self) -> Iterator[tuple[Mapping[str, RuleSetting], str | None]]:
        layers = self.loaded.config.rule_layers
        sources = self.loaded.rule_sources[: len(layers)]
        return zip_longest(layers, sources)

    def _package_entries(
        self, pending: list[ConfigIssue]
    ) -> dict[str, dict[str, _Setting]]:
        return {
            name: self._entries(
                contract.rules,
                f"{contract.style_location or f'overrides.{name}'}.rules",
                excluded=self._project_rules,
                pending=pending,
            )
            for name, contract in self.config.structure.contracts.items()
        }

    def _member_entries(
        self, pending: list[ConfigIssue]
    ) -> dict[str, dict[str, _Setting]]:
        return {
            path: self._entries(
                member.rules,
                f"members.{path}.rules",
                excluded=self._strict_guard(),
                pending=pending,
            )
            for path, member in self.config.members.items()
        }

    def _validate_settings(self, pending: list[ConfigIssue], *, validate: bool) -> None:
        pending.extend(self._scoped_root_limit_issues())
        if validate:
            self._validate_root_broad(self.loaded, pending)
            self._suspend_dormant_rules()
        pending.extend(self._unknown_ignore_issues())
        if pending:
            raise ConfigError(pending, self.source)
        self._validate_member_overrides()
        if validate:
            self._validate_policies()
        self._validate_strict_coverage()
        self._validate_project_rule_scopes()

    def _scoped_root_limit_issues(self) -> list[ConfigIssue]:
        scopes = [
            *(
                _RuleScope(f"overrides.{name}.rules", contract.rules)
                for name, contract in self.config.overrides.items()
            ),
            *(
                _RuleScope(f"members.{path}.rules", member.rules)
                for path, member in self.config.members.items()
            ),
        ]
        issues: list[ConfigIssue] = []
        for location, rules, _ in scopes:
            limits = [
                key for key, setting in rules.items() if _limit(setting) is not None
            ]
            issues.extend(
                ConfigIssue(f"{location}.{key}.max", _ROOT_SCOPE)
                for key in limits
                if self.codes.get(key) in _ROOT_LIMITS
            )
        return issues

    def _unknown_ignore_issues(self) -> list[ConfigIssue]:
        return [
            ConfigIssue(
                f"ignore[{index}].rule",
                f'unknown rule "{entry.rule}"{self._suggestion(entry.rule)}',
            )
            for index, entry in enumerate(self.config.ignore)
            if not self.rules.matching_codes(entry.rule)
        ]

    def _validate_strict_coverage(self) -> None:
        declared = {
            path: setting
            for path, settings in self._members.items()
            if (setting := settings.get(_STRICT_COVERAGE)) is not None
        }
        if self._strict_guard():
            issues = [
                ConfigIssue(
                    f"members.{path}.rules.{_STRICT_COVERAGE}",
                    "strict coverage must remain an error; use reasoned project.exclude entries instead",
                )
                for path, setting in declared.items()
                if setting.value != "error"
            ]
        else:
            issues = [
                ConfigIssue(
                    setting.location,
                    "architecture/uncovered-source covers the whole workspace; enable it in the root rules",
                )
                for setting in declared.values()
                if setting.enables
            ]
        if issues:
            raise ConfigError(issues, self.source)
        guards = [
            layer[_STRICT_COVERAGE]
            for layer in self._layers
            if _STRICT_COVERAGE in layer
        ]
        if self._strict_guard() and guards[-1].value != "error":
            raise ConfigError(
                [
                    ConfigIssue(
                        guards[-1].location,
                        "architecture/uncovered-source is a guard and always reports errors; use error or off",
                    )
                ],
                self.source,
            )

    def _validate_project_rule_scopes(self) -> None:
        for name, settings in self._packages.items():
            if self._project_rules & settings.keys():
                raise ConfigError(
                    [
                        ConfigIssue(
                            f"overrides.{name}.rules",
                            "test-file and project rules must be configured at project level; use ignore.paths for individual test files",
                        )
                    ],
                    self.source,
                )

    def _policy_source(self, rule: RuleContract) -> str | None:
        for pattern in rule.config:
            key = pattern.split("<", maxsplit=1)[0].rstrip(".")
            if (source := self.loaded.source_for(key)) is not None:
                return source
        return None

    def _policy_origin(self, rule: RuleContract) -> RuleOrigin:
        key = self._policy_key(rule)
        if key is not None:
            source = self.loaded.source_for(key)
            return RuleOrigin("policy", key, self.loaded.display_source(source))
        entry = f"rules.{rule.name}"
        if entry in self.loaded.origins:
            return self._entry_origin(entry, self.loaded.source_for(entry))
        return RuleOrigin("policy")

    def _entry_origin(self, key: str, source: str | None) -> RuleOrigin:
        return RuleOrigin(
            "project" if self._is_own(source) else "base",
            key,
            self.loaded.display_source(source),
        )

    def _is_own(self, source: str | None) -> bool:
        return source is None or source == self.loaded.path.as_posix()

    def _policy_key(self, rule: RuleContract) -> str | None:
        activation = getattr(rule, "activation", None)
        if activation is None:
            return None
        if (option := activation.option) is not None:
            if activation.accept(getattr(self.config.structure, option)):
                key = f"style.{option}"
                return key if key in self.loaded.origins else None
            return next(
                (
                    f"{contract.style_location or f'overrides.{name}'}.{option}"
                    for name, contract in self.config.structure.contracts.items()
                    if activation.accept(getattr(contract, option))
                ),
                None,
            )
        scopes = [
            ("", self.config),
            *(
                (scope.location.removesuffix("architecture"), scope.config)
                for scope in architecture_scopes(self.config)[1:]
            ),
        ]
        return next(
            (
                f"{prefix}{key}"
                for (prefix, config), key in product(scopes, activation.keys)
                if f"{prefix}{key}" in self.loaded.origins and attrgetter(key)(config)
            ),
            None,
        )

    def _target_settings(
        self,
        code: str,
        ctx: AnalysisContext,
        *,
        module: str | None,
        path: str | None,
    ) -> Iterator[_Setting]:
        for layer in self._layers:
            if (setting := layer.get(code)) is not None:
                yield setting
        if (member := self._member_for(ctx, module, path)) is not None and (
            setting := self._members[member].get(code)
        ) is not None:
            yield setting
        if module:
            candidates = sorted(
                (
                    contract
                    for contract in ctx.contracts.resolved
                    if module == contract.package
                    or module.startswith(contract.package + ".")
                ),
                key=lambda contract: contract.priority,
            )
            for contract in candidates:
                for settings in (self._implied_packages, self._packages):
                    if (setting := settings[contract.name].get(code)) is not None:
                        yield setting

    def _scoped_rule_names(self) -> set[str]:
        settings = _all_settings(*self._members.values(), *self._packages.values())
        return {
            code
            for code, setting in settings
            if not setting.broad or setting.value == "off"
        }

    def _declared_enablements(
        self,
    ) -> list[tuple[RuleContract, tuple[tuple[str, ...], ...]]]:
        result: list[tuple[RuleContract, tuple[tuple[str, ...], ...]]] = []
        for rule in self.rules.rules:
            activation = getattr(rule, "activation", None)
            if activation is None or getattr(rule, "enabled_by_default", False):
                continue
            declared = any(activation.matches(policy) for policy in self._policies)
            if not declared or self._apply_layers(rule.code, None) is not None:
                continue
            if self._activated_by_policy(rule):
                result.append((rule, (_ROOT_RULES,)))
                continue
            if rule.code in self._scoped_names:
                continue
            result.append(
                (
                    rule,
                    tuple(
                        ("overrides", name, "rules")
                        for name, contract in self.config.structure.contracts.items()
                        if activation.accept(getattr(contract, activation.option))
                    ),
                )
            )
        return result

    def _activated_by_policy(self, rule: RuleContract) -> bool:
        activation = getattr(rule, "activation", None)
        if activation is None or not any(
            activation.matches(policy) for policy in self._policies
        ):
            return False
        root = self.config.workspace_base or self.config
        option = activation.option
        if (
            activation.matches(root)
            if option is None
            else activation.accept(getattr(root.structure, option))
        ):
            return True
        return rule.code not in self._scoped_names and (
            activation.required or option is None
        )

    def _suspend_dormant_rules(self) -> None:
        own = [
            layer
            for layer, (_, source) in zip(
                self._layers, self._root_entries(), strict=True
            )
            if self._is_own(source)
        ]
        for rule, policy in missing_policies(self.rules, self._policies):
            severity = self._apply_layers(rule.code, None)
            decision = self._deciding_setting(rule.code, None)
            if decision is None or severity in (None, "off"):
                continue
            if any(rule.code in layer and layer[rule.code].enables for layer in own):
                continue
            file = self.loaded.display_source(decision.source)
            self.dormant[rule.code] = DormantRule(rule.name, severity, file, policy)
        self._layers = [
            {code: entry for code, entry in layer.items() if code not in self.dormant}
            for layer in self._layers
        ]

    def _validate_policies(self) -> None:
        issues = []
        for rule, policy in missing_policies(self.rules, self._policies):
            root_enabled = self._apply_layers(rule.code, None) not in (None, "off")
            root_layers = self._layers if root_enabled else []
            location = next(
                (
                    setting.location
                    for layer in (
                        *root_layers,
                        *self._members.values(),
                        *self._packages.values(),
                    )
                    if (setting := layer.get(rule.code)) is not None and setting.enables
                ),
                None,
            )
            if location is None:
                continue
            severity = f"{location}.severity"
            issues.append(
                ConfigIssue(
                    severity if severity in self.loaded.origins else location,
                    f"{rule.name} is enabled but its policy is missing; it requires that "
                    f"{policy[0].lower()}{policy[1:]}",
                )
            )
        if issues:
            raise ConfigError(issues, self.source)

    def _declared_value(self, rule: RuleContract) -> str | None:
        option = getattr(getattr(rule, "activation", None), "option", None)
        if option is not None and getattr(self.config.structure, option) is None:
            return self._apply_layers(rule.code, None)
        return self.global_value(rule)

    def _deciding_setting(self, code: str, value: str | None) -> _Setting | None:
        winner = None
        for layer in self._layers:
            if (setting := layer.get(code)) is not None:
                updated = setting.apply(value)
                if not setting.broad or setting.value == "off" or updated != value:
                    winner = setting
                value = updated
        return winner

    def _apply_layers(
        self, code: str, value: str | None, *, upto: int | None = None
    ) -> str | None:
        for layer in self._layers[:upto]:
            if (setting := layer.get(code)) is not None:
                value = setting.apply(value)
        return value

    def _validate_member_overrides(self, ctx: AnalysisContext | None = None) -> None:
        if self._base_loaded is None:
            return
        root = RuleSettings(self.rules, self._base_loaded, validate=False)
        root_ctx = None
        if ctx is not None:
            from smelt.analysis.context import (  # noqa: PLC0415 -- Only scoped comparisons need another analysis context.
                AnalysisContext,
            )

            root_ctx = AnalysisContext(ctx.root, root.config, store=ctx.store)
            root_ctx.files = replace(ctx.files, config=root.config)
        issues: list[ConfigIssue] = []
        members = self.config.members
        for member_path, member in members.items():
            overrides = (
                _RuleScope(
                    f"members.{member_path}.overrides.{name}.rules",
                    contract.rules,
                    contract.match,
                )
                for name, contract in member.structure.contracts.items()
            )
            for scope in (
                _RuleScope(f"members.{member_path}.rules", member.rules),
                *overrides,
            ):
                lowered = self._lowered_rules(scope, root, root_ctx, member=member_path)
                issues.extend(
                    ConfigIssue(
                        f"{scope.location}.{selector}",
                        self._weakening_message(
                            selector, affected, scope.rules[selector]
                        ),
                    )
                    for selector, affected in lowered.items()
                )
        if issues:
            raise ConfigError(issues, self.source)

    def _lowered_rules(
        self,
        scope: _RuleScope,
        root: RuleSettings,
        root_ctx: AnalysisContext | None,
        *,
        member: str,
    ) -> dict[str, list[RuleContract]]:
        lowered: dict[str, list[RuleContract]] = {}
        guard = self._strict_guard()
        entries = self._entries(scope.rules, scope.location, excluded=guard)
        for code, setting in entries.items():
            rule = self.rules.by_code(code)
            if rule is None or code in guard or setting.reason is not None:
                continue
            values = [root._declared_value(rule) or "off"]
            if root_ctx is not None:
                values.extend(
                    root._member_values(
                        rule, root_ctx, member=member, pattern=scope.pattern
                    )
                )
            if _RANK[setting.value] < max(_RANK[value] for value in values):
                lowered.setdefault(setting.selector, []).append(rule)
        return lowered

    def _member_values(
        self,
        rule: RuleContract,
        ctx: AnalysisContext,
        *,
        member: str,
        pattern: str | None,
    ) -> Iterator[str]:
        for source in ctx.files.sources.values():
            if source.path.startswith(member + "/") and (
                pattern is None
                or any(
                    module_matches(pattern, prefix)
                    for prefix in module_prefixes(source.module)
                )
            ):
                severity = self.severity(rule, ctx, source.module, path=source.path)
                yield severity.value if severity is not None else "off"

    def _weakening_message(
        self, selector: str, affected: list[RuleContract], setting: RuleSetting
    ) -> str:
        if self._broad_selection(selector) is None:
            label = affected[0].name
        else:
            kind = "family " if selector != ALL_RULES else ""
            count = len(affected)
            label = f"{kind}{selector} ({count} {'rule' if count == 1 else 'rules'})"
        return f"lowering {label} below the inherited root severity requires {{severity: {setting}, reason: '...'}}"

    def _member_for(
        self, ctx: AnalysisContext, module: str | None, path: str | None
    ) -> str | None:
        if not self._members:
            return None
        location = path or (ctx.files.path_for_module(module) if module else None)
        if location is None:
            return None
        return next(
            (
                member
                for member in self._member_paths
                if location == member or location.startswith(member + "/")
            ),
            None,
        )

    def _default_enabled(self, rule: RuleContract) -> bool:
        return (
            bool(getattr(rule, "enabled_by_default", False))
            or rule.code in self._implied
        )

    def _package_enablements(self) -> dict[str, dict[str, _Setting]]:
        implied: dict[str, dict[str, _Setting]] = {name: {} for name in self._packages}
        for rule, locations in self._enablements:
            for location in locations:
                match location:
                    case ("overrides", name, "rules"):
                        contract = self.config.structure.contracts[name]
                        where = contract.style_location or f"overrides.{name}"
                        implied[name][rule.code] = _Setting(
                            rule.name,
                            rule.default_severity.value,
                            broad=False,
                            location=f"{where}.{getattr(getattr(rule, 'activation', None), 'option', None)}",
                            reason=None,
                            source=None,
                        )
        return implied

    def _entries(
        self,
        raw: Mapping[str, RuleSetting],
        location: str,
        *,
        excluded: frozenset[str] = frozenset(),
        source: str | None = None,
        pending: list[ConfigIssue] | None = None,
    ) -> dict[str, _Setting]:
        issues = self._limit_entry_issues(raw, location)
        raw = {
            key: value
            for key, value in raw.items()
            if _raw_value(value)
            or (
                location == "rules"
                and not any(self.codes.get(key) in layer for layer in self._layers)
            )
        }
        result: dict[str, _Setting] = {}
        for setting, codes in self._broad_settings(raw, location, source=source):
            if _raw_value(raw[setting.selector]) == "on":
                message = self._broad_help(setting.selector)
                issues.append(ConfigIssue(setting.location, message))
                continue
            covered = [code for code in codes if code not in excluded]
            result.update(dict.fromkeys(covered, setting))
        individual: set[str] = set()
        for key, value in raw.items():
            if self._broad_selection(key) is not None:
                continue
            named = self.codes.get(key)
            if named is None:
                issues.append(
                    ConfigIssue(
                        f"{location}.{key}",
                        f'unknown rule "{key}"{self._suggestion(key)}',
                    )
                )
            elif named in individual:
                issues.append(
                    ConfigIssue(f"{location}.{key}", f"{named} is already configured")
                )
            else:
                individual.add(named)
                severity = _raw_value(value) or "on"
                result[named] = _Setting(
                    key,
                    self._defaults[named] if severity == "on" else severity,
                    broad=False,
                    location=f"{location}.{key}",
                    reason=value.reason if isinstance(value, RuleOverride) else None,
                    source=source,
                )
        if pending is not None:
            pending.extend(issues)
        elif issues:
            raise ConfigError(issues, self.source)
        return result

    def _broad_settings(
        self, raw: Mapping[str, RuleSetting], location: str, *, source: str | None
    ) -> Iterator[_BroadSetting]:
        broad = sorted(
            (selection[0], key, selection[1])
            for key in raw
            if (selection := self._broad_selection(key)) is not None
        )
        for _, key, codes in broad:
            value = raw[key]
            setting = _Setting(
                key,
                _raw_value(value) or "on",
                broad=True,
                location=f"{location}.{key}",
                reason=value.reason if isinstance(value, RuleOverride) else None,
                source=source,
            )
            yield _BroadSetting(setting, codes)

    def _limit_entry_issues(
        self, raw: Mapping[str, RuleSetting], location: str
    ) -> list[ConfigIssue]:
        issues: list[ConfigIssue] = []
        for key, value in raw.items():
            if not isinstance(value, RuleOverride):
                continue
            issues.extend(self._parameter_issues(key, value, location))
            if value.max is None:
                continue
            where = f"{location}.{key}.max"
            if self._broad_selection(key) is not None:
                issues.append(
                    ConfigIssue(
                        where,
                        "max belongs to an individual rule; families and ALL can only disable or cap",
                    )
                )
            elif (code := self.codes.get(key)) is not None:
                issues.extend(_limit_issues(code, value.max, where))
            elif value.severity is None:
                issues.append(
                    ConfigIssue(
                        f"{location}.{key}",
                        f'unknown rule "{key}"{self._suggestion(key)}',
                    )
                )
        return issues

    def _parameter_issues(
        self, key: str, value: RuleOverride, location: str
    ) -> Iterator[ConfigIssue]:
        for field, rule in RULE_PARAMETERS.items():
            if getattr(value, field) is None:
                continue
            where = f"{location}.{key}.{field}"
            if self.codes.get(key) != rule:
                yield ConfigIssue(where, f"{field} belongs to {rule}")
            elif location != "rules" and field != "min_keys":
                yield ConfigIssue(where, _ROOT_SCOPE)

    def _strict_guard(self) -> frozenset[str]:
        if self.config.strict_coverage:
            return frozenset({_STRICT_COVERAGE})
        return frozenset()

    def _validate_scoped_selectors(self, ctx: AnalysisContext) -> None:
        config = self.config
        for name, member in config.members.items():
            if not any(self._broad_selection(key) for key in member.rules):
                continue
            paths = [
                path
                for path in ctx.files.all_python_paths()
                if path.startswith(name + "/")
            ]
            active = {
                rule.code
                for rule in self.rules.rules
                if any(
                    self.severity_for_path(rule, ctx, path) is not None
                    for path in paths
                )
            }
            self._validate_broad(
                member.rules,
                f"members.{name}.rules",
                self._members[name],
                active=active,
            )
        contracts = config.structure.contracts
        for name, contract in contracts.items():
            if not any(self._broad_selection(key) for key in contract.rules):
                continue
            packages = [
                resolved.package
                for resolved in ctx.contracts.resolved
                if resolved.name == name
            ]
            active = {
                rule.code
                for rule in self.rules.rules
                if any(
                    self.severity(rule, ctx, package) is not None
                    for package in packages
                )
            }
            self._validate_broad(
                contract.rules,
                f"overrides.{name}.rules",
                self._packages[name],
                active=active,
            )

    def _validate_root_broad(
        self, loaded: LoadedConfig, pending: list[ConfigIssue]
    ) -> None:
        settings = _all_settings(*self._members.values(), *self._packages.values())
        scoped = {code for code, setting in settings if setting.enables}
        for index, layer in enumerate(loaded.config.rule_layers):
            active = scoped | {
                rule.code
                for rule in self.rules.rules
                if self._apply_layers(
                    rule.code,
                    rule.default_severity.value
                    if self._default_enabled(rule)
                    else None,
                    upto=index,
                )
                not in (None, "off")
            }
            try:
                self._validate_broad(layer, "rules", self._layers[index], active=active)
            except ConfigError as exc:
                pending.extend(exc.issues)

    def _validate_broad(
        self,
        raw: Mapping[str, RuleSetting],
        location: str,
        entries: Mapping[str, _Setting],
        *,
        active: set[str] | None = None,
    ) -> None:
        broad = {
            key: set(selection[1])
            for key in raw
            if (selection := self._broad_selection(key)) is not None
        }
        if not broad:
            return
        if active is None:
            active = {
                rule.code
                for rule in self.rules.rules
                if self.global_value(rule) not in (None, "off")
            }
        active.update(code for code, setting in entries.items() if setting.enables)
        issues = []
        for key, codes in broad.items():
            path = f"{location}.{key}"
            if _raw_value(raw[key]) != "off" and not active.intersection(codes):
                issues.append(ConfigIssue(path, self._broad_help(key)))
            selected = active & {
                code for code, setting in entries.items() if setting.selector == key
            }
            self.selector_rules[path] = [
                rule.name for rule in self.rules.rules if rule.code in selected
            ]
        if issues:
            raise ConfigError(issues, self.source)

    def _broad_help(self, key: str) -> str:
        selection = self._broad_selection(key)
        codes = frozenset(selection[1]) if selection else frozenset()
        names = ", ".join(rule.name for rule in self.rules.rules if rule.code in codes)
        return f"a broad selector cannot enable rules in configuration; list the rules you want individually: {names}"

    def _broad_selection(self, key: str) -> tuple[int, tuple[str, ...]] | None:
        if key == ALL_RULES:
            return 0, tuple(self._defaults)
        if (family := self.rules.family_codes(key)) is not None:
            return 1, family
        return None

    def _suggestion(self, key: str) -> str:
        return _suggestion(key, self.codes)


_ROOT_SCOPE = "this limit applies to the whole project; set it in the root rules"
_ROOT_RULES = ("rules",)


def unknown_selectors(raw: Mapping[str, object], rules: RuleSet) -> list[ConfigIssue]:
    selectors = raw.get("rules")
    ignore = raw.get("ignore")
    found = [
        (f"rules.{key}", key)
        for key in (selectors if isinstance(selectors, dict) else {})
        if isinstance(key, str)
    ]
    found.extend(
        (f"ignore[{index}].rule", entry["rule"])
        for index, entry in enumerate(ignore if isinstance(ignore, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("rule"), str)
    )
    codes = rules.selectors()
    return [
        ConfigIssue(location, f'unknown rule "{name}"{_suggestion(name, codes)}')
        for location, name in found
        if not rules.matching_codes(name)
    ]


def _merged_parameters(inherited: JsonObject, entry: RuleSetting) -> JsonObject:
    if not isinstance(entry, RuleOverride):
        return {}
    own = entry.model_dump(mode="json", exclude={"severity"}, exclude_unset=True)
    merged = dict(inherited)
    for name, value in own.items():
        previous = merged.get(name)
        if isinstance(previous, dict) and isinstance(value, dict):
            merged[name] = previous | value
        else:
            merged[name] = value
    return {name: value for name, value in merged.items() if value is not None}


def _project_rule_codes(rules: RuleSet) -> frozenset[str]:
    return frozenset(
        rule.code
        for rule in rules.rules
        if getattr(rule, "scope", "source") != "source"
    )


def _root_enablements(
    enablements: list[tuple[RuleContract, tuple[tuple[str, ...], ...]]],
) -> frozenset[str]:
    return frozenset(
        rule.code for rule, locations in enablements if locations == (_ROOT_RULES,)
    )


def _workspace_base(loaded: LoadedConfig) -> LoadedConfig | None:
    base = loaded.config.workspace_base
    return replace(loaded, config=base) if base is not None else None


def _suggestion(key: str, codes: dict[str, str]) -> str:
    families = [category.value for category in Category]
    return selector_hint(key, [*codes, *families])


def _limit_issues(code: str, value: int, location: str) -> list[ConfigIssue]:
    if code not in _LIMIT_OPTIONS:
        names = ", ".join(_LIMIT_OPTIONS)
        return [
            ConfigIssue(location, f"this rule takes no max; max applies to {names}")
        ]
    minimum = _MINIMUM_MAX.get(code, 0)
    if value < minimum:
        return [ConfigIssue(location, f"max must be at least {minimum}")]
    return []


def _all_settings(
    *layers: Mapping[str, _Setting],
) -> Iterator[tuple[str, _Setting]]:
    return chain.from_iterable(layer.items() for layer in layers)


def _limit(setting: RuleSetting) -> int | None:
    return setting.max if isinstance(setting, RuleOverride) else None


def _raw_value(setting: RuleSetting) -> str | None:
    return setting.severity if isinstance(setting, RuleOverride) else setting
