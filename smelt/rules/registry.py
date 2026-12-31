from __future__ import annotations

import json
from functools import cached_property
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, TypedDict, cast

from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category, RuleDomain

from . import architecture, style
from .activation import POLICIES
from .base import Integration, RuleSet
from .project import project_rules

if TYPE_CHECKING:
    from smelt.config import LoadedConfig

    from .activation import PolicyActivation
    from .base import RuleContract, RuleDoc


class CatalogActivation(TypedDict):
    description: str
    option: str | None
    required: bool


class CatalogEntry(TypedDict):
    target: str
    code: str
    name: str
    category: str
    domain: str
    requires: list[str]
    enabled_by_default: bool
    architecture_scoped: bool
    scope: str
    fix_availability: str
    summary: str
    config: list[str]
    before_edit: bool
    instruction: str
    activation: CatalogActivation | None
    integration: NotRequired[str]
    import_roots: NotRequired[list[str]]


def catalog_metadata() -> list[CatalogEntry]:
    entries = []
    for rule in sorted(_builtin_rules(), key=lambda rule: rule.code):
        entry: CatalogEntry = {
            "target": f"{type(rule).__module__}:{type(rule).__name__}",
            "code": rule.code,
            "name": rule.name,
            "category": rule.category.value,
            "domain": rule.domain.value,
            "requires": sorted(index.value for index in rule.requires),
            "enabled_by_default": rule.enabled_by_default,
            "architecture_scoped": getattr(rule, "architecture_scoped", False),
            "scope": getattr(rule, "scope", "source"),
            "fix_availability": getattr(
                rule, "fix_availability", FixAvailability.NONE
            ).value,
            "summary": rule.summary,
            "config": list(rule.config),
            "before_edit": rule.explain().before_edit,
            "instruction": rule.explain().canonical,
            "activation": _activation_metadata(POLICIES.get(rule.code)),
        }
        if rule.integration is not None:
            entry["integration"] = str(rule.integration)
            entry["import_roots"] = sorted(rule.import_roots)
        entries.append(entry)
    return entries


def build_rule_set(
    loaded: LoadedConfig | None = None, *, lazy: bool = False
) -> RuleSet:
    custom = project_rules(loaded) if loaded else []
    if lazy:
        entries = json.loads(
            Path(__file__).with_name("catalog.json").read_text(encoding="utf-8")
        )
        rules: list[RuleContract] = [_LazyRule(entry) for entry in entries]
    else:
        rules = _builtin_rules()
    return RuleSet(tuple(sorted([*rules, *custom], key=lambda rule: rule.code)))


def _load(target: str, domain: RuleDomain) -> RuleContract:
    module, name = target.split(":")
    rule = cast("RuleContract", getattr(import_module(module), name)())
    rule.domain = domain
    return rule


class _LazyRule:
    def __init__(self, metadata: CatalogEntry) -> None:
        self.code = str(metadata["code"])
        self.name = str(metadata["name"])
        self.category = Category(metadata["category"])
        self.domain = RuleDomain(metadata["domain"])
        self.integration = (
            Integration(metadata["integration"]) if "integration" in metadata else None
        )
        self.import_roots = frozenset(metadata.get("import_roots", ()))
        self.requires = frozenset(Index(value) for value in metadata["requires"])
        self.scope = str(metadata["scope"])
        self.enabled_by_default = bool(metadata["enabled_by_default"])
        self.activation = POLICIES.get(self.code)
        self.architecture_scoped = bool(metadata["architecture_scoped"])
        self.fix_availability = FixAvailability(metadata["fix_availability"])
        self.summary = str(metadata["summary"])
        self.config = tuple(metadata["config"])
        self._target = str(metadata["target"])

    def explain(self) -> RuleDoc:
        return self._implementation.explain()

    @cached_property
    def _implementation(self) -> RuleContract:
        return _load(self._target, self.domain)


def _activation_metadata(
    activation: PolicyActivation | None,
) -> CatalogActivation | None:
    if activation is None:
        return None
    return {
        "description": activation.description,
        "option": activation.option,
        "required": activation.required,
    }


def _builtin_rules() -> list[RuleContract]:
    return [
        *(_load(target, RuleDomain.STYLE) for target in style.IMPLEMENTATIONS),
        *(
            _load(target, RuleDomain.ARCHITECTURE)
            for target in architecture.IMPLEMENTATIONS
        ),
    ]
