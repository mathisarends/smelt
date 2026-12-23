from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from smelt.analysis.context import AnalysisContext
from smelt.config.workspace import debt_scopes
from smelt.diagnostics.debt import outdated_violations
from smelt.engine.exception_sites import exception_sites
from smelt.rules.renames import (
    removed_rule,
    v3_rule_name,
)

from .review_catalog import MERGED_NAMES, review_catalog
from .settings import RuleSettings

if TYPE_CHECKING:
    from collections.abc import Iterator

    from smelt.config import LoadedConfig
    from smelt.rules.base import RuleContract, RuleSet


@dataclass(frozen=True, slots=True)
class RuleReview:
    changes: tuple[str, ...]
    decisions: tuple[str, ...]


def review_rules(loaded: LoadedConfig) -> RuleReview:
    rules = review_catalog()
    ctx = AnalysisContext(loaded.root, loaded.config, store=loaded.source)
    settings = RuleSettings(rules, loaded, validate=False)
    settings.validate_packages(ctx)

    groups: dict[str, list[RuleContract]] = defaultdict(list)
    for former in rules.rules:
        groups[v3_rule_name(former.name)].append(former)

    changes: list[str] = []
    decisions: list[str] = []
    for target, sources in sorted(groups.items()):
        if len(sources) == 1:
            continue
        for scope, levels in _effective_settings(settings, ctx, sources):
            if len(set(levels.values())) > 1:
                evidence = ", ".join(
                    f"{name}={level}" for name, level in levels.items()
                )
                decisions.append(
                    f"{scope}: choose one severity for {target} ({evidence})"
                )
            else:
                level = next(iter(levels.values()))
                changes.append(f"{scope}: {target}: {level}")

    for location, selector in _selectors(loaded):
        rule = rules.lookup(selector)
        if rule is None:
            if _changed_selection(selector, rules):
                decisions.append(
                    f"{location}: review the changed membership of {selector}"
                )
            continue
        target = v3_rule_name(rule.name)
        if selector != target and len(groups.get(target, [])) == 1:
            changes.append(f"{location}: {selector} -> {target}")

    exceptions = _review_exceptions(ctx, rules, groups)
    changes.extend(exceptions.changes)
    decisions.extend(exceptions.decisions)
    decisions.extend(_policies(loaded))
    return RuleReview(tuple(changes), tuple(decisions))


@dataclass(frozen=True, slots=True)
class _Scope:
    label: str
    parent: str = ""
    member: str | None = None
    package: str | None = None

    def applies(self, rule: RuleContract, ctx: AnalysisContext) -> bool:
        if rule.code == "LAY003":
            contract = ctx.contracts.policy_for(self.package or "", "private_modules")
            return bool(contract and contract.spec.private_modules == "forbid")
        policy = getattr(rule, "activation", None)
        if policy is None or not policy.required:
            return True
        config = next(
            (
                scope.config
                for scope in ctx.architecture_scopes
                if scope.member == self.member
            ),
            ctx.config,
        )
        return bool(policy.matches(config))


def _effective_settings(
    settings: RuleSettings, ctx: AnalysisContext, sources: list[RuleContract]
) -> Iterator[tuple[str, dict[str, str]]]:
    inherited: dict[str, dict[str, str]] = {}
    for scope in _scopes(ctx):
        levels: dict[str, str] = {}
        for rule in sources:
            if scope.applies(rule, ctx):
                severity = settings.severity(
                    rule, ctx, scope.package, path=scope.member
                )
                levels[rule.name] = severity.value if severity else "off"
        inherited[scope.label] = levels
        parent = inherited.get(scope.parent, {})
        if levels == parent or not levels:
            continue
        if any(value != "off" for value in (*levels.values(), *parent.values())):
            yield scope.label, levels


def _scopes(ctx: AnalysisContext) -> Iterator[_Scope]:
    yield _Scope("root")
    owners: dict[str, str] = {}
    for path, member in sorted(ctx.config.members.items()):
        owners.update(dict.fromkeys(member.packages, path))
        yield _Scope(f"member {path}", parent="root", member=path)
    packages = {contract.package for contract in ctx.contracts.resolved}
    for package in sorted(packages):
        owner = owners.get(package.split(".", 1)[0])
        parent = package.rpartition(".")[0]
        while parent and parent not in packages:
            parent = parent.rpartition(".")[0]
        inherited = f"member {owner}" if owner else "root"
        yield _Scope(
            f"package {package}",
            parent=f"package {parent}" if parent else inherited,
            member=owner,
            package=package,
        )


class _Selector(NamedTuple):
    location: str
    value: str


def _selectors(loaded: LoadedConfig) -> Iterator[_Selector]:
    config = loaded.config
    for index, layer in enumerate(config.rule_layers):
        source = (
            loaded.rule_sources[index] if index < len(loaded.rule_sources) else None
        )
        if source:
            source = source.removeprefix(loaded.root.as_posix() + "/")
        for selector in layer:
            yield _Selector(f"{source or loaded.path.name} rules", selector)
    for path, member in sorted(config.members.items()):
        for selector in member.rules:
            yield _Selector(f"members.{path}.rules", selector)
    for name, contract in config.structure.contracts.items():
        for selector in contract.rules:
            location = contract.style_location or f"overrides.{name}"
            yield _Selector(f"{location}.rules", selector)


def _review_exceptions(
    ctx: AnalysisContext, rules: RuleSet, groups: dict[str, list[RuleContract]]
) -> RuleReview:
    changes: list[str] = []
    decisions: list[str] = []
    for exception in exception_sites(ctx):
        selector = exception.selector
        location = exception.location
        if exception.problem:
            decisions.append(f"{location}: {exception.problem}")
            continue
        if selector in MERGED_NAMES:
            continue
        if removed_rule(selector):
            continue
        rule = rules.lookup(selector)
        if rule is None:
            if exception.inline:
                decisions.append(
                    f"{location}: replace {selector} with a full rule name ({exception.reason})"
                )
            elif _changed_selection(selector, rules):
                decisions.append(
                    f"{location}: review the scope of {selector} ({exception.reason})"
                )
            continue
        target = v3_rule_name(rule.name)
        if len(groups.get(target, [])) > 1:
            decisions.append(
                f"{location}: {selector} would also suppress other findings under {target}; "
                f"write {target} to accept that scope or remove the exception ({exception.reason})"
            )
        elif selector != target:
            changes.append(f"{location}: {selector} -> {target}")

    return RuleReview(tuple(changes), tuple(decisions))


def _changed_selection(selector: str, rules: RuleSet) -> bool:
    if selector.upper() == "ALL":
        return False
    family = selector.lower().removesuffix("/")
    previous = set(rules.matching_codes(selector))
    current = {
        rule.code
        for rule in rules.rules
        if v3_rule_name(rule.name).startswith(family + "/")
    }
    return not current or previous != current


def _policies(loaded: LoadedConfig) -> Iterator[str]:
    config = loaded.config
    for scope in debt_scopes(config):
        if outdated_violations(loaded.root / scope.path, store=loaded.source):
            yield (
                f"debt: the findings in {scope.path} cannot be converted; keep a copy for "
                "review, then remove the file and its debt setting. After the migration, "
                "`smelt debt` records a new baseline"
            )
