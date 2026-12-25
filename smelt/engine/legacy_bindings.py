from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.config.composition import compose_config
from smelt.config.errors import ConfigError, ConfigIssue
from smelt.config.locations import config_files, raw_config
from smelt.config.policy_format import expand_policy

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from smelt.analysis.context import AnalysisContext
    from smelt.config.documents import JsonObject
    from smelt.config.source import SourceStore
    from smelt.diagnostics.violation import Violation

_V4_BLOCKING_DEFAULTS = frozenset(
    {
        "api/forbidden-module-import",
        "api/forbidden-symbol-import",
        "api/misplaced-dunder-all",
        "api/missing-required-module",
        "architecture/composition-root-leak",
        "architecture/cross-feature-import",
        "architecture/eager-optional-import",
        "architecture/forbidden-importer",
        "architecture/forbidden-layer-dependency",
        "architecture/import-cycle",
        "architecture/member-boundary",
        "architecture/shared-imports-feature",
        "architecture/uncovered-source",
        "architecture/undeclared-member-dependency",
        "architecture/unknown-layer",
        "docs/excess-document-words",
        "docs/excess-instruction-words",
        "docs/missing-document-budget",
        "fastapi/missing-route-contract",
        "fastapi/redundant-router-name",
        "idioms/bundled-instance-assignment",
        "layout/definition-order",
        "layout/file-name-convention",
        "layout/forbidden-comment",
        "layout/forbidden-docstring",
        "layout/import-style-convention",
        "layout/module-docstring-convention",
        "layout/module-logger-name-convention",
        "layout/module-name-convention",
        "layout/workspace-layout-convention",
        "meta/missing-suppression-reason",
        "modeling/discriminator-name-convention",
        "modeling/forbidden-class-affix",
        "modeling/misplaced-discriminator",
        "modeling/prefer-error-name",
        "tests/excess-patches",
        "tests/forbidden-mock",
        "tests/forbidden-test-import",
        "tests/misplaced-test",
        "tests/private-access",
        "tests/string-patch-target",
        "typing/forbidden-future-annotations",
    }
)


class LegacyRoot:
    def __init__(self, path: Path, store: SourceStore) -> None:
        composed = compose_config(path, store)
        self.raw = composed.raw
        self.layers: list[JsonObject] = []
        for rules, source in zip(
            composed.rule_layers, composed.rule_sources, strict=True
        ):
            layer = self._normalize(rules, source)
            self.layers.append(layer)

    def _normalize(self, rules: JsonObject, source: str) -> JsonObject:
        layer = dict(rules)
        for name, value in rules.items():
            if not isinstance(value, dict) or "severity" in value or "state" in value:
                continue
            if not self._inherited(name, source):
                layer[name] = "on"
        return layer

    def _inherited(self, name: str, source: str) -> bool:
        capped = False
        for rules in self.layers:
            cap = _cap(rules, name)
            if name in rules or cap == "off":
                return True
            if cap in ("error", "warning", "hint"):
                capped = True
        if capped:
            message = (
                "removing an inherited cap could enable this parameter-only rule. "
                "Set its severity explicitly to on or off before migrating."
            )
            raise ConfigError([ConfigIssue(f"rules.{name}", message)], source)
        return False


class WasBlocking:
    def __init__(self, path: Path, store: SourceStore, root: LegacyRoot) -> None:
        self._layers = root.layers
        self._overrides = _overrides(root.raw)
        self._members: dict[str, JsonObject] = {}
        for file in config_files(path, store=store).members:
            name = file.parent.relative_to(path.parent).as_posix()
            raw = raw_config(file, store=store)
            self._members[name] = _rules(raw)
            for key, entries in _overrides(raw).items():
                self._overrides[f"{name}:{key}"] = entries

    def __call__(self, finding: Violation, ctx: AnalysisContext) -> bool:
        name = finding.rule
        default = name in _V4_BLOCKING_DEFAULTS
        result = default
        for rules in self._scopes(finding.path, ctx):
            if (value := legacy_level(rules.get(name))) is not None:
                result = value == "error" or (value == "on" and default)
            elif _cap(rules, name) in ("warning", "hint", "off"):
                result = False
        return result

    def _scopes(self, path: str | None, ctx: AnalysisContext) -> Iterator[JsonObject]:
        yield from self._layers
        if not path:
            return
        if (member := ctx.workspace.member_for_path(path)) and member in self._members:
            yield self._members[member]
        source = ctx.files.source_for_path(path)
        if source and self._overrides:
            contracts = sorted(
                ctx.contracts.resolved, key=lambda contract: contract.priority
            )
            for contract in contracts:
                if source.module == contract.package or source.module.startswith(
                    contract.package + "."
                ):
                    yield self._overrides.get(contract.name, {})


def legacy_level(value: object) -> object:
    return value.get("severity") if isinstance(value, dict) else value


def _cap(rules: JsonObject, name: str) -> object:
    if name == "architecture/uncovered-source":
        return None
    family = name.partition("/")[0]
    value = rules.get(family, rules.get(family + "/", rules.get("ALL")))
    return legacy_level(value)


def _overrides(raw: JsonObject) -> dict[str, JsonObject]:
    scopes = expand_policy({"overrides": raw.get("overrides")}, None).get("overrides")
    if not isinstance(scopes, dict):
        return {}
    return {
        name: entries
        for name, scope in scopes.items()
        if isinstance(scope, dict) and isinstance(entries := scope.get("rules"), dict)
    }


def _rules(raw: JsonObject) -> JsonObject:
    rules = raw.get("rules")
    return rules if isinstance(rules, dict) else {}
