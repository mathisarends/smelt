"""Review the loss of independent settings before migrating a v2 rule catalog."""

from __future__ import annotations

import io
import re
import tokenize
from collections import Counter, defaultdict
from copy import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from smelt.analysis.context import AnalysisContext
from smelt.analysis.errors import AnalysisError
from smelt.config.workspace import debt_scopes
from smelt.diagnostics.debt import outdated_violations
from smelt.diagnostics.legacy_codes import V2_NAMES
from smelt.diagnostics.violation import Category
from smelt.engine.rule_settings import RuleSettings
from smelt.rules.activation import PolicyActivation, option_policy
from smelt.rules.base import RuleSet
from smelt.rules.project import ProjectRule
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import (
    migration_catalog,
    removed_rule,
    v2_rule_name,
    v2_rule_names,
    v3_rule_name,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from smelt.config.loader import LoadedConfig
    from smelt.rules.base import RuleContract


@dataclass(frozen=True, slots=True)
class RuleReview:
    changes: tuple[str, ...]
    decisions: tuple[str, ...]


_MERGED = {
    name
    for name, count in Counter(map(v3_rule_name, V2_NAMES.values())).items()
    if count > 1
}
_V2_POLICY = {
    "ARC003": PolicyActivation(
        "A layer's third_party policy restricts dependencies.",
        lambda config: any(
            layer.third_party.default == "deny" or layer.third_party.deny
            for layer in config.architecture.layers.values()
        ),
    ),
    "LAY001": PolicyActivation(
        "style.forbidden_names contains naming restrictions.",
        lambda config: bool(config.structure.forbidden_names),
    ),
    "LAY003": option_policy(
        "private_modules",
        "style or a package override sets private_modules to forbid.",
        lambda value: value == "forbid",
    ),
    "VIS004": option_policy(
        "public_attribute_boundary",
        "style or a package override sets public_attribute_boundary.",
        required=False,
    ),
    "VIS001": None,
    "VIS002": None,
    "VIS009": None,
    "VIS010": None,
}


class _ReviewRuleSet(RuleSet):
    def selectors(self) -> dict[str, str]:
        selectors = super().selectors()
        # Releases before v3 also renamed rules; their last v2 name decides.
        selectors |= {
            key: selectors[name]
            for key in migration_catalog()
            if (name := v2_rule_name(key)) in selectors
        }
        # Shared bases and reviewed files can already use the new names.
        return selectors | {
            v3_rule_name(name): selectors[name]
            for name in V2_NAMES.values()
            if v3_rule_name(name) not in _MERGED and name in selectors
        }

    def lookup(self, code_or_name: str) -> RuleContract | None:
        previous = v2_rule_names(code_or_name)
        if len(previous) == 1:
            return super().lookup(previous[0])
        return super().lookup(v2_rule_name(code_or_name))

    def matching_codes(self, selector: str) -> tuple[str, ...]:
        previous = v2_rule_names(selector)
        if len(previous) > 1:
            return tuple(rule.code for rule in self.rules if rule.name in previous)
        return super().matching_codes(selector)

    def family_codes(self, selector: str) -> tuple[str, ...] | None:
        prefix = selector.lower().removesuffix("/") + "/"
        return (
            tuple(rule.code for rule in self.rules if rule.name.startswith(prefix))
            or None
        )


def review_rules(loaded: LoadedConfig) -> RuleReview:
    rules = _review_catalog(loaded)
    ctx = AnalysisContext(loaded.root, loaded.config, store=loaded.source)
    # Merged names can enable a former rule without its policy. The comparison
    # leaves that rule out, and the converted file is validated in full.
    settings = RuleSettings(rules, loaded, validate=False)
    settings.validate_packages(ctx)

    groups: dict[str, list[RuleContract]] = defaultdict(list)
    for builtin in rules.rules:
        if builtin.category != Category.PROJECT:
            groups[v3_rule_name(builtin.name)].append(builtin)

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


def _review_catalog(loaded: LoadedConfig) -> RuleSet:
    """Reconstruct v2 selection and activation without shipping its detectors."""
    current = {rule.name: rule for rule in build_rule_set(lazy=True).rules}
    rules: list[RuleContract] = []
    for code, name in V2_NAMES.items():
        if removed_rule(name):
            continue
        rule = copy(current[v3_rule_name(name)])
        rule.name = name
        if v3_rule_name(name) in _MERGED or v3_rule_name(name).startswith("api/"):
            rule.code = code
        if code in _V2_POLICY:
            rule.__dict__["activation"] = _V2_POLICY[code]
        rules.append(rule)
    rules.extend(ProjectRule(declaration) for declaration in loaded.project_rules)
    return _ReviewRuleSet(rules)


@dataclass(frozen=True, slots=True)
class _Scope:
    label: str
    parent: str = ""
    member: str | None = None
    package: str | None = None

    def applies(self, rule: RuleContract, ctx: AnalysisContext) -> bool:
        # A missing requirement never becomes an implicit choice to turn a rule off.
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
    """Compare only applicable detectors, omitting settings inherited unchanged."""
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
    for exception in _exceptions(ctx):
        selector = exception.selector
        location = exception.location
        if exception.problem:
            decisions.append(f"{location}: {exception.problem}")
            continue
        if selector in _MERGED:
            continue  # The new name already accepts every merged finding.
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
        if rule.category != Category.PROJECT and len(groups.get(target, [])) > 1:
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
    for declaration in loaded.project_rules:
        if declaration.name.startswith("api/"):
            yield f"plugins: move {declaration.name} out of the new built-in api family"
    for scope in debt_scopes(config):
        # An empty baseline has nothing to review; the migration converts it.
        if outdated_violations(loaded.root / scope.path, store=loaded.source):
            yield (
                f"debt: the findings in {scope.path} cannot be converted; keep a copy for "
                "review, then remove the file and its debt setting. After the migration, "
                "`smelt debt` records a new baseline"
            )


_DIRECTIVE = re.compile(
    r"#\s*smelt:\s*(ignore-file|ignore-next|ignore)\b(?:\[([^\]]*)\])?(?:\s*--\s*(.*))?"
)


@dataclass(frozen=True, slots=True)
class _ExceptionSite:
    location: str
    selector: str
    reason: str
    inline: bool = False
    problem: str = ""


def _exceptions(ctx: AnalysisContext) -> Iterator[_ExceptionSite]:
    members = ctx.config.members
    # The loader appends each member's entries to those of the root.
    own = len(ctx.config.ignore) - sum(len(m.ignore) for m in members.values())
    declared = {"": ctx.config.ignore[:own]} | {
        f"members.{path}.": member.ignore for path, member in members.items()
    }
    for owner, entries in declared.items():
        for index, entry in enumerate(entries):
            location = f"{owner}ignore[{index}].rule"
            yield _ExceptionSite(location, entry.rule, entry.reason)
    for path in sorted(ctx.files.all_python_paths()):
        source = ctx.files.read_text(path)
        if "smelt:" not in source:
            continue
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type != tokenize.COMMENT:
                    continue
                match = _DIRECTIVE.search(token.string)
                if match is not None:
                    location = f"{path}:{token.start[0]}"
                    yield from _inline_exceptions(location, match)
        except (tokenize.TokenError, SyntaxError) as error:
            raise AnalysisError(
                f"cannot inspect inline exceptions in {path}: {error}"
            ) from error


def _inline_exceptions(location: str, match: re.Match[str]) -> Iterator[_ExceptionSite]:
    kind, selectors, reason = match.groups("")
    names = [name.strip() for name in selectors.split(",") if name.strip()]
    problem = ""
    if kind == "ignore-file":
        problem = "move the file exception to a reasoned YAML ignore entry"
    elif len(names) != 1:
        problem = (
            "name one full rule and give a reason, or use a scoped YAML ignore entry"
        )
    elif not reason.strip():
        problem = "add a reason after --"
    yield _ExceptionSite(
        location, selectors.strip(), reason.strip(), inline=True, problem=problem
    )
