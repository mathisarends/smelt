from __future__ import annotations

from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol

from smelt.config import LoadedConfig

from .architecture_brief import ArchitectureBrief, architecture_brief
from .module_policies import ModulePolicies, module_policies
from .policy_briefs import layer_assignment, rule_brief, style_brief
from .provenance import PolicySources, policy_sources
from .target_findings import TargetFindings, target_findings
from .targets import Target, TargetKind, governing_view, target_info, target_package

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.analysis.context import AnalysisContext
    from smelt.diagnostics.report import Report
    from smelt.model import ModuleKind

    from .policy_briefs import LayerAssignment, RuleDetail, StyleOption


class _Brief[DocumentT](Protocol):
    def to_json(self) -> DocumentT:
        """Return the brief as a value that json.dumps accepts."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Briefing:
    target: Target
    package: str | None
    module_kind: ModuleKind | None
    layer: str | None
    layer_assignment: LayerAssignment | None
    architecture: ArchitectureBrief
    policies: ModulePolicies
    rules: Mapping[str, str]
    rule_details: Mapping[str, RuleDetail]
    style: Mapping[str, StyleOption]
    sources: PolicySources
    findings: TargetFindings

    @property
    def feature_planned(self) -> bool:
        return (
            self.target.planned
            and self.target.feature is not None
            and self.target.feature not in self.architecture.features
        )

    def to_json(self) -> dict[str, Any]:
        if self.target.document is not None:
            return {
                "schema_version": 2,
                "scope": self.target.kind,
                "path": self.target.path,
                "planned": self.target.planned,
                "document": asdict(self.target.document),
                "rules": dict(self.rules),
                "rule_details": _serialized(self.rule_details),
                "dropped_entries": [i.to_json() for i in self.sources.dropped_entries],
                "analysis_error": self.findings.analysis_error,
                "violations": self.findings.to_json(),
            }
        architecture = self.architecture
        cross_feature = architecture.cross_feature_policy
        graph = architecture.import_graph
        policies = self.policies
        workspace = self.sources.workspace
        return {
            "schema_version": 2,
            "scope": self.target.kind,
            "feature": self.target.feature,
            "feature_planned": self.feature_planned,
            "module": self.target.module,
            "path": self.target.path,
            "package": self.package,
            "module_kind": self.module_kind.value if self.module_kind else None,
            "layer": self.layer,
            "layer_assignment": _optional(self.layer_assignment),
            "central": architecture.central,
            "is_wiring": architecture.is_wiring,
            "planned": self.target.planned,
            "boundary_policy": architecture.boundary_policy,
            "coverage": architecture.coverage.to_json(),
            "contracts": [contract.to_json() for contract in policies.contracts],
            "canonical_exports": dict(policies.canonical_exports),
            "file_naming": dict(policies.file_naming),
            "import_style": _optional(policies.import_style),
            "header_policy": _serialized(policies.headers),
            "naming_policy": _serialized(policies.naming),
            "ordering_policy": _optional(policies.ordering),
            "python_target": policies.python_target.to_json(),
            "test_policy": {
                **policies.tests.model_dump(mode="json"),
                "max_patches_per_test": policies.max_patches_per_test,
            },
            "type_dispatch_policy": _optional(policies.type_dispatch),
            "rules": dict(self.rules),
            "rule_details": _serialized(self.rule_details),
            "style": _serialized(self.style),
            "configuration_diagnostics": list(self.sources.diagnostics),
            "dropped_entries": [i.to_json() for i in self.sources.dropped_entries],
            "member": workspace.member if workspace else None,
            "architecture_source": workspace.architecture if workspace else None,
            "rule_sources": list(workspace.rules) if workspace else [],
            "policy_hash": self.sources.policy_hash,
            **architecture.import_policies.to_json(),
            "imports": {
                "transitive": graph.transitive,
                "type_checking": graph.type_checking,
                "cycles": list(graph.cycles),
                "type_checking_cycles": graph.type_checking_cycles,
            },
            "features": list(architecture.features),
            "layers": [layer.to_json() for layer in architecture.layers],
            "cross_feature": architecture.cross_feature,
            "cross_feature_policy": {
                "default": cross_feature.default,
                "allow": cross_feature.entries(),
            }
            if cross_feature is not None
            else None,
            "shared": list(architecture.shared),
            "composition_root": list(architecture.composition_root),
            "wiring": list(architecture.wiring),
            "tests": list(policies.test_locations),
            "violations": self.findings.to_json(),
            "analysis_error": self.findings.analysis_error,
        }


def _serialized[T](briefs: Mapping[str, _Brief[T]]) -> dict[str, T]:
    return {name: brief.to_json() for name, brief in briefs.items()}


def _optional[T](brief: _Brief[T] | None) -> T | None:
    return brief.to_json() if brief is not None else None


def build_briefing(
    ctx: AnalysisContext,
    target: Target,
    report: Report | None,
    *,
    analysis_error: str | None = None,
    loaded: LoadedConfig | None = None,
) -> Briefing:
    ctx, architecture_key = governing_view(ctx, target)
    if loaded is None:
        loaded = LoadedConfig(ctx.config, ctx.root / "smelt.yml")
    info = target_info(ctx.model, target)
    package = target_package(ctx.model, target)
    module = target.module or package
    path = target.path or ctx.files.path_for_module(package or "")
    style = style_brief(ctx, module, loaded)
    rules, rule_details = rule_brief(ctx, loaded, module=module, path=path, style=style)
    if target.document is not None:
        rule_details = {
            name: detail
            for name, detail in rule_details.items()
            if target.document.applies(name) and detail.state != "off"
        }
    if target.kind in (TargetKind.DOCUMENT, TargetKind.TEST):
        rules = {name: rules[name] for name in rule_details}
    return Briefing(
        target=target,
        package=package,
        module_kind=info.kind if info else None,
        layer=info.layer if info else None,
        layer_assignment=layer_assignment(info, loaded, architecture_key),
        architecture=architecture_brief(ctx, target, info, loaded=loaded),
        policies=module_policies(ctx, target, module=module, path=path),
        rules=MappingProxyType(rules),
        rule_details=MappingProxyType(rule_details),
        style=MappingProxyType(style),
        sources=policy_sources(ctx, loaded, path=path, module=module),
        findings=target_findings(ctx, target, report, analysis_error=analysis_error),
    )
