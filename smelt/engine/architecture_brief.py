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
    from smelt.analysis.context import AnalysisContext
    from smelt.config import LoadedConfig
    from smelt.config.architecture import (
        CrossFeatureConfig,
        ImportsConfig,
        ThirdPartyPolicy,
    )
    from smelt.model import ArchitectureModel, ModuleInfo

    from .targets import Target


@dataclass(frozen=True, slots=True)
class LayerBrief:
    name: str
    package: str | None
    may_depend_on: tuple[str, ...]
    third_party: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "package": self.package,
            "may_depend_on": list(self.may_depend_on),
            "third_party": self.third_party,
        }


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
) -> ArchitectureBrief:
    model = ctx.model
    arch = ctx.config.architecture
    package = target_package(model, target)
    coverage = coverage_brief(ctx, target, info=info)
    return ArchitectureBrief(
        features=tuple(sorted(model.features)),
        layers=_layers(model, target.feature),
        cross_feature=_cross_feature(
            model, info, targeted=bool(loaded.architecture_files)
        ),
        cross_feature_policy=arch.cross_feature if model.has_features else None,
        shared=tuple(arch.shared),
        composition_root=tuple(arch.composition_root),
        wiring=_wiring(ctx, package or target.module),
        central=bool(info and info.central),
        is_wiring=bool(info and info.wiring),
        boundary_policy=_covered_policy(
            info, coverage, scoped=arch.wiring_scope == "feature"
        ),
        coverage=coverage,
        import_graph=arch.import_graph,
        import_policies=import_policies(
            ctx,
            target.module or package,
            loaded.config.architecture,
            source=lambda key: policy_source(loaded, key),
            startup_loads=ctx.startup_loads,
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
            _third_party(layer.third_party),
        )
        for name, layer in model.layers.items()
    )


def _third_party(policy: ThirdPartyPolicy) -> str:
    if policy.default == "deny":
        return f"only {', '.join(policy.allow)}" if policy.allow else "none"
    return f"not {', '.join(policy.deny)}" if policy.deny else "all allowed"


def _cross_feature(
    model: ArchitectureModel, info: ModuleInfo | None, *, targeted: bool
) -> str | None:
    if info and (info.central or info.kind is ModuleKind.SHARED):
        return "none (must not import features)"
    scoped = model.config.architecture.wiring_scope == "feature"
    if info and (info.wiring or info.kind is ModuleKind.COMPOSITION_ROOT):
        if not scoped:
            return "allowed (wiring/composition-root exception)"
        if info.kind is ModuleKind.COMPOSITION_ROOT:
            return "public entries and registered wiring modules"
        if info.feature is None:
            return "none (central wiring must not import features)"
    if not model.has_features:
        return None
    return _cross_feature_grants(
        model.config.architecture.cross_feature, info if targeted else None
    )


def _cross_feature_grants(cross: CrossFeatureConfig, info: ModuleInfo | None) -> str:
    if cross.default == "allow":
        return "allowed"
    if info and info.feature and info.layer and not cross.pairs():
        importer = f"{info.feature}.{info.layer}"
        targets = [
            edge.target
            for edge in cross.allow
            if not isinstance(edge, str) and edge.source == importer
        ]
        return f"only {', '.join(targets)}" if targets else "none"
    pairs = [label.replace(" -> ", " → ") for label in cross.labels()]
    return f"only {', '.join(pairs)}" if pairs else "none"


def _wiring(ctx: AnalysisContext, package: str | None) -> tuple[str, ...]:
    wiring = ctx.config.architecture.wiring
    if package is None:
        return tuple(wiring)
    modules = [m for m in ctx.files.sources if is_within(m, package)]
    return tuple(p for p in wiring if any(module_matches(p, m) for m in modules))


def _covered_policy(
    info: ModuleInfo | None, coverage: CoverageBrief, *, scoped: bool
) -> str:
    if scoped and info and (info.wiring or info.kind is ModuleKind.COMPOSITION_ROOT):
        return _scoped_wiring(info)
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


def _scoped_wiring(info: ModuleInfo) -> str:
    if info.kind is ModuleKind.COMPOSITION_ROOT:
        return "Register declared wiring modules here. Other feature imports must use public entry points."
    if not info.feature:
        return "May wire central layers. Do not import features."
    return "May wire layers in its own feature. Cross-feature, public and third-party policies still apply."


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
