from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from smelt.analysis.coverage import CoverageEntry
from smelt.config.patterns import module_matches
from smelt.model import ModuleKind, is_within

from .coverage_brief import CoverageBrief, PlannedPlacement, coverage_brief
from .import_policies import ImportPolicies, import_policies
from .policy_briefs import policy_source
from .targets import target_package

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.analysis.context import AnalysisContext
    from smelt.config import LoadedConfig
    from smelt.config.architecture import (
        ArchitectureConfig,
        CrossFeatureConfig,
        ImportsConfig,
    )
    from smelt.model import ArchitectureModel, ModuleInfo

    from .targets import Target


@dataclass(frozen=True, slots=True)
class LayerBrief:
    name: str
    package: str | None
    may_depend_on: tuple[str, ...]
    inherited: Mapping[str, str]
    third_party: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "package": self.package,
            "may_depend_on": [*self.may_depend_on, *self.inherited],
            "inherited": dict(self.inherited),
            "third_party": self.third_party,
        }

    def access(self) -> str:
        return ", ".join(map(self._entry, self.may_depend_on)) or "(nothing)"

    def _entry(self, listed: str) -> str:
        granted = [name for name, entry in self.inherited.items() if entry == listed]
        return f"{listed} (+ {', '.join(granted)})" if granted else listed


@dataclass(frozen=True, slots=True, kw_only=True)
class ArchitectureBrief:
    features: tuple[str, ...]
    layers: tuple[LayerBrief, ...]
    cross_feature: str | None
    cross_feature_policy: CrossFeatureConfig | None
    shared: tuple[str, ...]
    composition_root: tuple[str, ...]
    wiring: tuple[str, ...]
    central: bool
    is_wiring: bool
    boundary_policy: str
    coverage: CoverageBrief
    import_graph: ImportsConfig
    import_policies: ImportPolicies


def architecture_brief(
    ctx: AnalysisContext,
    target: Target,
    info: ModuleInfo | None,
    *,
    loaded: LoadedConfig,
    architecture_key: str,
) -> ArchitectureBrief:
    model = ctx.model
    arch = ctx.config.architecture
    package = target_package(model, target)
    coverage = coverage_brief(ctx, target, info=info)
    return ArchitectureBrief(
        features=tuple(sorted(model.features)),
        layers=_layers(model, target.feature),
        cross_feature=_cross_feature(model, info),
        cross_feature_policy=arch.cross_feature if model.has_features else None,
        shared=tuple(arch.shared),
        composition_root=tuple(arch.composition_root),
        wiring=_wiring(ctx, package or target.module),
        central=bool(info and info.central),
        is_wiring=bool(info and info.wiring),
        boundary_policy=_covered_policy(info, coverage),
        coverage=coverage,
        import_graph=arch.import_graph,
        import_policies=import_policies(
            ctx,
            target.module or package,
            loaded.config.architecture,
            architecture_key=architecture_key,
            source=lambda key: policy_source(loaded, key),
        ),
    )


def _layers(model: ArchitectureModel, feature: str | None) -> tuple[LayerBrief, ...]:
    return tuple(
        LayerBrief(
            name,
            model.layer_package(feature, name)
            if feature is not None or not model.has_features
            else None,
            tuple(layer.may_depend_on),
            model.config.architecture.inherited_layers(name),
            _third_party(model.config.architecture, name),
        )
        for name, layer in model.layers.items()
    )


def _third_party(arch: ArchitectureConfig, layer: str) -> str:
    libraries = arch.libraries_of(layer)
    if libraries is None:
        return "all but reserved" if arch.module_libraries() else "all allowed"
    return f"only {', '.join(libraries)}" if libraries else "none"


def _cross_feature(model: ArchitectureModel, info: ModuleInfo | None) -> str | None:
    if info and (info.central or info.kind is ModuleKind.SHARED):
        return "none (must not import features)"
    if info and (info.wiring or info.kind is ModuleKind.COMPOSITION_ROOT):
        return "allowed (wiring/composition-root exception)"
    if not model.has_features:
        return None
    cross = model.config.architecture.cross_feature
    if cross.default == "allow":
        return "allowed"
    pairs = [label.replace(" -> ", " → ") for label in cross.labels()]
    return f"only {', '.join(pairs)}" if pairs else "none"


def _wiring(ctx: AnalysisContext, package: str | None) -> tuple[str, ...]:
    wiring = ctx.config.architecture.wiring
    if package is None:
        return tuple(wiring)
    modules = [m for m in ctx.files.sources if is_within(m, package)]
    return tuple(p for p in wiring if any(module_matches(p, m) for m in modules))


def _covered_policy(info: ModuleInfo | None, coverage: CoverageBrief) -> str:
    match coverage.found:
        case CoverageEntry(status="uncovered"):
            return "This file is outside the analyzed packages. Select its package and source root, then assign an architecture role before implementing here."
        case CoverageEntry(status="excluded"):
            return "This file is explicitly outside the analyzed policy. Review its exclusion reason before using it for new production code."
        case CoverageEntry(status="facade"):
            return "Package facade: keep implementation and assembly in classified modules. Named exports retain their providers' restrictions when transitive import checking is enabled."
        case PlannedPlacement(policy_status="unclassified"):
            return "This planned placement has no architecture role. Choose a declared layer or explicitly assign the intended package before implementing here."
        case _:
            return _boundary_policy(info)


def _boundary_policy(info: ModuleInfo | None) -> str:  # noqa: PLR0911 -- Each architecture role has its own policy description.
    if info is None:
        return "Layer and feature boundaries apply as configured; wiring and composition roots have exceptions."
    if info.kind is ModuleKind.COMPOSITION_ROOT:
        return "May import across layers and features; ordinary modules must not import the composition root."
    if info.wiring:
        access = (
            "May import across layer boundaries; must not import features. "
            if info.central or info.kind is ModuleKind.SHARED
            else "May import across layers and features. "
        )
        return (
            access + "Third-party policy still applies to assigned layers. "
            "Only composition roots, other wiring modules and its package facade may import wiring."
        )
    if info.kind is ModuleKind.UNCLASSIFIED:
        return (
            "Layer and feature boundaries are not enforced for this module. "
            "Composition-root/wiring import restrictions (architecture/composition-root-leak) and configured cycle checks (architecture/import-cycle) still apply. "
            "Add its package to layer_modules for the intended layer, or list it in shared or composition_root."
        )
    if info.central:
        return "The assigned layer's boundaries apply; central modules must not import features."
    if info.kind is ModuleKind.SHARED:
        return "Shared modules must not import features; composition-root/wiring restrictions and cycle checks still apply."
    return "Layer, cross-feature and composition-root/wiring restrictions apply as configured."
