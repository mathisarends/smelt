from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from smelt.analysis.coverage import is_governed
from smelt.config.errors import did_you_mean
from smelt.config.loader import LoadedConfig
from smelt.config.patterns import module_matches
from smelt.diagnostics.violation import Severity
from smelt.engine.coverage import policy_hash
from smelt.engine.import_policies import ImportPolicies, import_policies
from smelt.engine.policy_briefs import (
    layer_assignment,
    policy_source,
    rule_brief,
    style_brief,
)
from smelt.model import ModuleKind, is_within
from smelt.rules.testing.location import mirror_path

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.analysis.context import AnalysisContext
    from smelt.config.architecture import ThirdPartyPolicy
    from smelt.config.replaced_lists import DroppedEntries
    from smelt.diagnostics.report import Report
    from smelt.engine.document_context import DocumentContext
    from smelt.model import ArchitectureModel, ModuleInfo


class TargetError(ValueError):
    pass


class TargetKind(StrEnum):
    PROJECT = "project"
    FEATURE = "feature"
    PACKAGE = "package"
    MODULE = "module"
    TEST = "test"
    DOCUMENT = "document"


@dataclass(frozen=True, slots=True)
class Target:
    kind: TargetKind
    feature: str | None = None
    module: str | None = None
    path: str | None = None
    planned: bool = False
    document: DocumentContext | None = None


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
class Briefing:
    target: Target
    package: str | None
    module_kind: ModuleKind | None
    layer: str | None
    features: tuple[str, ...]
    layers: tuple[LayerBrief, ...]
    cross_feature: str | None
    shared: tuple[str, ...]
    composition_root: tuple[str, ...]
    wiring: tuple[str, ...]
    central: bool
    tests: tuple[str, ...]
    is_wiring: bool
    boundary_policy: str
    transitive: bool
    type_checking: str
    cycles: tuple[str, ...]
    type_checking_cycles: str
    import_policies: ImportPolicies
    canonical_exports: Mapping[str, str]
    file_naming: Mapping[str, str]
    cross_feature_policy: dict[str, Any] | None
    policy_hash: str
    analysis_error: str | None
    violations: Mapping[str, int]
    violation_codes: tuple[str, ...]
    coverage: Mapping[str, Any]
    contracts: tuple[dict[str, Any], ...]
    import_style: dict[str, Any] | None
    header_policy: Mapping[str, Any]
    naming_policy: Mapping[str, Any]
    ordering_policy: dict[str, Any] | None
    python_target: Mapping[str, Any]
    test_policy: Mapping[str, Any]
    type_dispatch_policy: dict[str, Any] | None
    rules: Mapping[str, str]
    rule_details: Mapping[str, dict[str, Any]]
    style: Mapping[str, dict[str, Any]]
    configuration_warnings: tuple[str, ...]
    dropped_entries: tuple[DroppedEntries, ...]
    workspace_policy: WorkspacePolicy | None
    layer_assignment: dict[str, str | bool] | None

    @property
    def feature_planned(self) -> bool:
        return (
            self.target.planned
            and self.target.feature is not None
            and self.target.feature not in self.features
        )

    def to_json(self) -> dict[str, Any]:
        if self.target.document is not None:
            return {
                "schema_version": 1,
                "scope": self.target.kind,
                "path": self.target.path,
                "planned": self.target.planned,
                "document": asdict(self.target.document),
                "rules": dict(self.rules),
                "rule_details": dict(self.rule_details),
                "dropped_entries": [i.to_json() for i in self.dropped_entries],
                "analysis_error": self.analysis_error,
                "violations": None
                if self.analysis_error
                else {**self.violations, "rules": list(self.violation_codes)},
            }
        return {
            "schema_version": 1,
            "scope": self.target.kind,
            "feature": self.target.feature,
            "feature_planned": self.feature_planned,
            "module": self.target.module,
            "path": self.target.path,
            "package": self.package,
            "module_kind": self.module_kind.value if self.module_kind else None,
            "layer": self.layer,
            "layer_assignment": self.layer_assignment,
            "central": self.central,
            "is_wiring": self.is_wiring,
            "planned": self.target.planned,
            "boundary_policy": self.boundary_policy,
            "coverage": dict(self.coverage),
            "contracts": list(self.contracts),
            "canonical_exports": dict(self.canonical_exports),
            "file_naming": dict(self.file_naming),
            "import_style": self.import_style,
            "header_policy": dict(self.header_policy),
            "naming_policy": dict(self.naming_policy),
            "ordering_policy": self.ordering_policy,
            "python_target": dict(self.python_target),
            "test_policy": dict(self.test_policy),
            "type_dispatch_policy": self.type_dispatch_policy,
            "rules": dict(self.rules),
            "rule_details": dict(self.rule_details),
            "style": dict(self.style),
            "configuration_warnings": list(self.configuration_warnings),
            "dropped_entries": [i.to_json() for i in self.dropped_entries],
            "member": self.workspace_policy.member if self.workspace_policy else None,
            "architecture_source": self.workspace_policy.architecture
            if self.workspace_policy
            else None,
            "rule_sources": list(self.workspace_policy.rules)
            if self.workspace_policy
            else [],
            "policy_hash": self.policy_hash,
            **self.import_policies.to_json(),
            "imports": {
                "transitive": self.transitive,
                "type_checking": self.type_checking,
                "cycles": list(self.cycles),
                "type_checking_cycles": self.type_checking_cycles,
            },
            "features": list(self.features),
            "layers": [layer.to_json() for layer in self.layers],
            "cross_feature": self.cross_feature,
            "cross_feature_policy": self.cross_feature_policy,
            "shared": list(self.shared),
            "composition_root": list(self.composition_root),
            "wiring": list(self.wiring),
            "tests": list(self.tests),
            "violations": None
            if self.analysis_error
            else {**self.violations, "rules": list(self.violation_codes)},
            "analysis_error": self.analysis_error,
        }


def resolve_target(ctx: AnalysisContext, raw: str | None) -> Target:
    if raw is None or raw.strip("/") in ("", "."):
        return Target(TargetKind.PROJECT)
    model = ctx.model
    if raw in model.features:
        return Target(TargetKind.FEATURE, feature=raw)
    path = raw.strip("/")
    files = ctx.files
    module_path = files.path_for_module(raw)
    if module_path is not None:
        path = module_path
    source = files.source_for_path(path)
    if source is not None:
        info = model.info(source.module)
        feature = info.feature if info else None
        return Target(
            TargetKind.MODULE, feature=feature, module=source.module, path=path
        )
    for package in files.packages.values():
        if package.path == path:
            info = model.info(package.module)
            feature = info.feature if info else None
            return Target(TargetKind.PACKAGE, feature, package.module, path)
    inventory = next(
        (
            entry
            for entry in ctx.coverage.entries
            if entry.path == path or entry.module == raw
        ),
        None,
    )
    if inventory is not None:
        return Target(TargetKind.MODULE, module=inventory.module, path=inventory.path)
    planned = PurePosixPath(path)
    if not ctx.store.exists(ctx.root / path) and planned.suffix == ".py":
        for parent in planned.parents:
            ancestor = next(
                (p for p in files.packages.values() if p.path == str(parent)), None
            )
            if ancestor is None:
                continue
            segments = planned.relative_to(parent).with_suffix("").parts
            if all(segment.isidentifier() for segment in segments):
                is_package = planned.name == "__init__.py"
                relative = segments[:-1] if is_package else segments
                module = ".".join((ancestor.module, *relative))
                info = model.planned_info(module, is_package=is_package)
                return Target(
                    TargetKind.MODULE,
                    info.feature if info else None,
                    module,
                    path,
                    planned=True,
                )
    candidates = [*model.features, *(p.path for p in files.packages.values())]
    msg = (
        f'"{raw}" is neither a feature nor a source path{did_you_mean(raw, candidates)}'
    )
    if model.features:
        msg += f"; features: {', '.join(sorted(model.features))}"
    raise TargetError(msg)


def build_briefing(
    ctx: AnalysisContext,
    target: Target,
    report: Report | None,
    *,
    analysis_error: str | None = None,
    loaded: LoadedConfig | None = None,
) -> Briefing:
    ctx, architecture_key = governing_view(ctx, target)
    model = ctx.model
    arch = ctx.config.architecture
    info = target_info(model, target)
    package = None
    if target.feature is not None:
        package = model.feature_package_for(target.feature)
    layers = tuple(
        LayerBrief(
            name,
            model.layer_package(target.feature, name)
            if target.feature is not None or not model.has_features
            else None,
            tuple(layer.may_depend_on),
            _third_party(layer.third_party),
        )
        for name, layer in model.layers.items()
    )
    scoped = (
        [v for v in report.violations if _violation_in(ctx, v.path, target)]
        if report
        else []
    )
    exempt = bool(info and (info.wiring or info.kind is ModuleKind.COMPOSITION_ROOT))
    cross_feature = _cross_feature(model) if model.has_features else None
    coverage = coverage_brief(ctx, target, info=info)
    target_path = target.path or ctx.files.path_for_module(package or "")
    module = target.module or package
    policy_file = (
        loaded
        if loaded is not None
        else LoadedConfig(ctx.config, ctx.root / "smelt.yml")
    )
    workspace_policy = _workspace_sources(
        ctx, target_path, loaded=loaded, module=module
    )
    style = style_brief(ctx, module, policy_file)
    rules, rule_details = rule_brief(
        ctx, policy_file, module=module, path=target_path, style=style
    )
    if target.document is not None:
        rule_details = {
            name: detail
            for name, detail in rule_details.items()
            if target.document.applies(name) and detail["severity"] != "off"
        }
    if target.kind in (TargetKind.DOCUMENT, TargetKind.TEST):
        rules = {name: rules[name] for name in rule_details}
    if info and (info.central or info.kind is ModuleKind.SHARED):
        cross_feature = "none (must not import features)"
    elif exempt:
        cross_feature = "allowed (wiring/composition-root exception)"
    violation_codes = {v.code for v in scoped}
    return Briefing(
        target=target,
        package=package,
        module_kind=info.kind if info else None,
        layer=info.layer if info else None,
        layer_assignment=layer_assignment(info, policy_file, architecture_key),
        features=tuple(sorted(model.features)),
        layers=layers,
        cross_feature=cross_feature,
        shared=tuple(arch.shared),
        composition_root=tuple(arch.composition_root),
        wiring=_wiring(ctx, package or target.module),
        central=bool(info and info.central),
        tests=_tests(ctx, target),
        is_wiring=bool(info and info.wiring),
        boundary_policy=_covered_policy(info, coverage),
        transitive=arch.import_graph.transitive,
        type_checking=arch.import_graph.type_checking,
        cycles=tuple(arch.import_graph.cycles),
        type_checking_cycles=arch.import_graph.type_checking_cycles,
        import_policies=import_policies(
            ctx,
            module,
            policy_file.config.architecture,
            source=lambda key: policy_source(policy_file, key),
            startup_loads=ctx.startup_loads,
        ),
        canonical_exports=MappingProxyType(
            dict(ctx.config.structure.canonical_exports)
        ),
        file_naming=MappingProxyType(
            ctx.config.structure.file_naming.model_dump(exclude_none=True)
        ),
        cross_feature_policy={
            "default": arch.cross_feature.default,
            "allow": arch.cross_feature.entries(),
        }
        if model.has_features
        else None,
        policy_hash=policy_hash(
            ctx.config, extensions=loaded.extensions if loaded else ()
        ),
        analysis_error=analysis_error,
        violations=MappingProxyType(
            {
                "errors": sum(v.severity is Severity.ERROR for v in scoped),
                "warnings": sum(v.severity is Severity.WARNING for v in scoped),
                "hints": sum(v.severity is Severity.HINT for v in scoped),
            }
        ),
        violation_codes=tuple(sorted(violation_codes)),
        coverage=MappingProxyType(coverage),
        contracts=tuple(ctx.contracts.describe(target.module or package)),
        import_style=ctx.contracts.style_brief(target.module or package),
        header_policy=MappingProxyType(
            ctx.contracts.header_brief(target.module or package)
        ),
        naming_policy=MappingProxyType(
            ctx.contracts.naming_brief(target.module or package)
        ),
        ordering_policy=ctx.contracts.ordering_brief(target.module or package),
        test_policy=MappingProxyType(
            {
                **ctx.config.tests.model_dump(mode="json"),
                "max_patches_per_test": ctx.config.max_patches_per_test,
            }
        ),
        type_dispatch_policy=ctx.contracts.dispatch_brief(target.module or package),
        rules=MappingProxyType(rules),
        rule_details=MappingProxyType(rule_details),
        style=MappingProxyType(style),
        configuration_warnings=tuple(str(issue) for issue in policy_file.warnings),
        dropped_entries=policy_file.dropped_entries(),
        workspace_policy=workspace_policy,
        python_target=MappingProxyType(
            ctx.python_targets.for_path(
                ctx.root / target_path if target_path else None
            ).to_json()
        ),
    )


def governing_view(ctx: AnalysisContext, target: Target) -> tuple[AnalysisContext, str]:
    model = ctx.model
    if not model.parts:
        return ctx, "architecture"
    module = target.module
    if module is None and target.feature is not None:
        module = model.feature_package_for(target.feature)
    if module is None:
        return ctx, "architecture"
    part = model.part_for(module)
    if part is model:
        return ctx, "architecture"
    index = model.parts.index(part)
    scope = ctx.architecture_scopes[index]
    return ctx.architecture_view(scope), scope.location


def target_info(model: ArchitectureModel, target: Target) -> ModuleInfo | None:
    if target.module is None:
        return None
    if target.planned and target.path is not None:
        return model.planned_info(
            target.module, is_package=PurePosixPath(target.path).name == "__init__.py"
        )
    return model.info(target.module)


@dataclass(frozen=True, slots=True)
class WorkspacePolicy:
    member: str
    architecture: str | None
    rules: tuple[str, ...]


def coverage_brief(
    ctx: AnalysisContext, target: Target, *, info: ModuleInfo | None
) -> dict[str, Any]:
    mode = "strict" if ctx.config.strict_coverage else "configured"
    if target.planned:
        governed = is_governed(info, layers_declared=bool(ctx.model.layers))
        return {
            "mode": mode,
            "status": "planned",
            "policy_status": "governed" if governed else "unclassified",
            "reason": "Planned placement; no source has been analyzed at this path yet.",
        }
    if target.path:
        entry = ctx.coverage.for_path(target.path)
        if entry is not None:
            return {"mode": mode, **entry.to_json()}
    entries = [
        entry
        for entry in ctx.coverage.entries
        if target.feature is None or entry.feature == target.feature
    ]
    return {
        "mode": mode,
        "complete": ctx.coverage.complete
        if target.feature is None
        else all(
            entry.status in ("governed", "facade", "excluded") for entry in entries
        ),
        "files": len(entries),
    }


def _workspace_sources(
    ctx: AnalysisContext,
    path: str | None,
    *,
    loaded: LoadedConfig | None,
    module: str | None,
) -> WorkspacePolicy | None:
    if loaded is None:
        return None
    if path is None and module is not None and module in ctx.files.packages:
        path = ctx.files.packages[module].path
    member = ctx.workspace.member_for_path(path)
    if member is None:
        return None
    root_config = loaded.path.name
    inputs = (
        list(loaded.inputs[: loaded.inputs.index(loaded.path) + 1])
        if loaded.path in loaded.inputs
        else [loaded.path]
    )
    member_file = loaded.origins.get(f"members.{member}")
    if member_file is not None:
        inputs.append(Path(member_file))
    config = loaded.config.members.get(member)
    architecture = None
    if member_file is not None and config is not None and config.governs_architecture:
        architecture = loaded.display_source(member_file)
    elif member == "." and loaded.config.architecture.has_layout:
        architecture = root_config
    sources = [loaded.display_source(path.as_posix()) for path in inputs]
    if module is not None:
        sources.extend(
            f"overrides ({contract.name})"
            for contract in sorted(
                ctx.contracts.resolved, key=lambda item: len(item.package)
            )
            if contract.spec.rules and is_within(module, contract.package)
        )
    return WorkspacePolicy(member, architecture, tuple(sources))


def _covered_policy(info: ModuleInfo | None, coverage: dict[str, Any]) -> str:
    if coverage.get("status") == "uncovered":
        return "This file is outside the analyzed packages. Select its package and source root, then assign an architecture role before implementing here."
    if coverage.get("status") == "excluded":
        return "This file is explicitly outside the analyzed policy. Review its exclusion reason before using it for new production code."
    if coverage.get("status") == "facade":
        return "Package facade: keep implementation and assembly in classified modules. Named exports retain their providers' restrictions when transitive import checking is enabled."
    if (
        coverage.get("status") == "planned"
        and coverage.get("policy_status") == "unclassified"
    ):
        return "This planned placement has no architecture role. Choose a declared layer or explicitly assign the intended package before implementing here."
    return _boundary_policy(info)


def _violation_in(ctx: AnalysisContext, path: str | None, target: Target) -> bool:
    if path is None:
        return False
    if target.kind is TargetKind.PROJECT:
        return True
    if target.path is not None:
        return path == target.path or path.startswith(f"{target.path}/")
    if target.feature is None:
        return False
    package = ctx.files.packages.get(ctx.model.feature_package_for(target.feature))
    return package is not None and path.startswith(f"{package.path}/")


def _third_party(policy: ThirdPartyPolicy) -> str:
    if policy.default == "deny":
        return f"only {', '.join(policy.allow)}" if policy.allow else "none"
    return f"not {', '.join(policy.deny)}" if policy.deny else "all allowed"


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
            "Add its package to the intended layer's modules list, or list it in shared or composition_root."
        )
    if info.central:
        return "The assigned layer's boundaries apply; central modules must not import features."
    if info.kind is ModuleKind.SHARED:
        return "Shared modules must not import features; composition-root/wiring restrictions and cycle checks still apply."
    return "Layer, cross-feature and composition-root/wiring restrictions apply as configured."


def _cross_feature(model: ArchitectureModel) -> str:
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


def _tests(ctx: AnalysisContext, target: Target) -> tuple[str, ...]:
    tests = ctx.config.tests
    if tests.layout != "mirror":
        return ("no layout enforced",)
    source = ctx.files.sources.get(target.module or "")
    if target.module and (
        target.planned or (source is not None and not source.is_package)
    ):
        path = mirror_path(ctx, target.module)
        return (f"mirror at {path}",) if path else ("mirror the source tree",)
    if target.feature is not None:
        package = ctx.model.feature_package_for(target.feature)
        path = mirror_path(ctx, f"{package}.<layer>.<module>")
        if path:
            return (f"mirror at {path}",)
    if target.kind is TargetKind.PACKAGE and target.module:
        path = mirror_path(ctx, f"{target.module}.<module>")
        if path:
            return (f"mirror at {path}",)
    return (f"mirror the source tree ({tests.mirror})",)
