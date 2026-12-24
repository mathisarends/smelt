from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING, Any

from smelt.diagnostics.violation import Category
from smelt.model import ModuleKind

from .targets import TargetKind

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.analysis.contracts import ContractBrief

    from .briefing import Briefing
    from .policy_briefs import PolicyOrigin, RuleActivation


def render_briefing(briefing: Briefing, ctx: AnalysisContext) -> str:
    lines = _header(briefing, ctx)
    lines.extend(
        f"Configuration warning: {warning}" for warning in briefing.sources.warnings
    )
    lines.extend(
        f"Dropped entries: {item.summary()}"
        for item in briefing.sources.dropped_entries
    )
    lines.append("")
    if briefing.target.kind in (TargetKind.TEST, TargetKind.DOCUMENT):
        lines.extend(_rule_lines(briefing))
        lines.extend(("", _violation_line(briefing)))
        return "\n".join(lines) + "\n"
    lines.append(
        textwrap.fill(
            briefing.architecture.boundary_policy,
            width=88,
            initial_indent="Policy: ",
            subsequent_indent="        ",
        )
    )
    if (assignment := briefing.layer_assignment) is not None:
        lines.append(
            f"Layer assignment: {assignment.source} {assignment.key} "
            f"(matches {assignment.prefix})"
        )
    lines.append(
        textwrap.fill(f"Coverage: {briefing.architecture.coverage.summary()}", width=88)
    )
    imports = (
        "Imports: direct and transitive dependencies checked (layers, features, shared, composition roots, third-party)"
        if briefing.architecture.import_graph.transitive
        else "Imports: direct only (indirect chains require architecture.import_graph.transitive: true)"
    )
    lines.append(imports)
    lines.extend(briefing.architecture.import_policies.lines())
    lines.extend(_contract_lines(briefing))
    if briefing.architecture.import_graph.type_checking_cycles != "include":
        lines.append(
            f"Type-checking cycle edges: {briefing.architecture.import_graph.type_checking_cycles}"
        )
    lines.append("")
    if briefing.module_kind is ModuleKind.UNCLASSIFIED:
        lines.extend(
            (
                *_wrap_tests(briefing.policies.test_locations),
                "",
                _violation_line(briefing),
            )
        )
        return "\n".join(lines) + "\n"
    if briefing.architecture.layers:
        lines.extend(_layer_lines(briefing))
    if briefing.architecture.cross_feature is not None:
        lines.append(f"Cross-feature:    {briefing.architecture.cross_feature}")
    if briefing.architecture.shared:
        lines.append(
            f"Shared:           {', '.join(briefing.architecture.shared)} (must not import features)"
        )
    if briefing.architecture.composition_root:
        lines.append(
            f"Composition root: {', '.join(briefing.architecture.composition_root)}"
        )
    if briefing.architecture.wiring:
        lines.append(f"Wiring:           {', '.join(briefing.architecture.wiring)}")
    lines.extend(
        (
            "",
            *_wrap_tests(briefing.policies.test_locations),
            "",
            _violation_line(briefing),
        )
    )
    return "\n".join(lines) + "\n"


def _contract_lines(briefing: Briefing) -> list[str]:
    lines = _rule_lines(briefing)
    lines.extend(
        f"File naming: {key}: {value}"
        for key, value in sorted(briefing.policies.file_naming.items())
    )
    lines.extend(
        f"Canonical export: {symbol} -> {export}"
        for symbol, export in sorted(briefing.policies.canonical_exports.items())
    )
    if briefing.policies.type_dispatch:
        policy = briefing.policies.type_dispatch.policy
        lines.append(
            f"Type dispatch: {policy.style} from {policy.min_branches} branches {_source_label(briefing.style['type_dispatch'].origin)}"
        )
    tests = briefing.policies.tests
    if tests.forbidden_mock_paths or briefing.policies.max_patches_per_test is not None:
        lines.append(
            f"Test quality: path/patch policies; mocks forbidden in {list(tests.forbidden_mock_paths)}; maximum patches {briefing.policies.max_patches_per_test}; excluded {list(tests.quality_exclude)}"
        )
    if briefing.policies.ordering:
        ordering = briefing.policies.ordering.policy
        lines.append(
            f"Definition ordering options {_source_label(briefing.style['ordering'].origin)}; module: {', '.join(ordering.module)}; class: {', '.join(ordering.class_order)}"
        )
    if (target := briefing.policies.python_target).minimum:
        lines.append(f"Minimum Python: {target.minimum} ({target.source})")
    for contract in briefing.policies.contracts:
        lines.extend(_package_api(contract))
    lines.extend(
        f"Style {name}: {_policy_value(name, option.value)} {_source_label(option.origin)}"
        for name, option in briefing.style.items()
        if name not in {"imports", "ordering", "type_dispatch"}
    )

    if briefing.policies.import_style:
        style = briefing.policies.import_style.policy
        lines.append(
            f"Import style: {style.style}, maximum relative level {style.max_relative_level} {_source_label(briefing.style['imports'].origin)}"
        )
    return lines


def _package_api(brief: ContractBrief) -> list[str]:
    contract = brief.contract
    spec = contract.spec
    if not (
        spec.required
        or contract.public is not None
        or spec.min_imports_to_bundle is not None
        or spec.min_importers_to_export is not None
        or spec.public_symbols
    ):
        return []
    entry_points = (
        "unrestricted"
        if contract.public is None
        else ", ".join(contract.public) or "none (private package)"
    )
    lines = [
        f"Package API {contract.name} ({contract.package}):",
        f"  Required: {', '.join(brief.required) or 'none'}",
        f"  Public: {entry_points}",
    ]
    if brief.target_public is not None:
        visibility = "public" if brief.target_public else "private"
        lines.append(f"  Target: {visibility} to callers outside {contract.package}")
    missing = {*brief.missing, *brief.missing_public}
    if missing:
        lines.append(f"  Missing: {', '.join(sorted(missing))}")
    if spec.min_imports_to_bundle is not None:
        lines.append(
            f"  Bundling hint: from {spec.min_imports_to_bundle} distinct modules per outside caller"
        )
    if spec.min_importers_to_export is not None:
        lines.append(
            f"  Export hint: from {spec.min_importers_to_export} outside importers per name; count tests: {spec.count_tests}"
        )
    for entry in spec.public_symbols:
        names = ", ".join(f"{contract.package}.{name}" for name in entry.names)
        lines.append(f"  Public by design: {names}; reason: {entry.reason}")
    return lines


def _rule_lines(briefing: Briefing) -> list[str]:
    return [
        f"Rule: {name}: {detail.severity} {_activation_label(detail.activation)}".rstrip()
        for name, detail in briefing.rule_details.items()
        if (detail.severity != "off" or detail.reason)
        and (
            briefing.target.kind in (TargetKind.PROJECT, TargetKind.TEST)
            or (detail.scope != "test" and detail.family is not Category.META)
        )
    ]


def _activation_label(activation: RuleActivation) -> str:
    if activation.origin is not None:
        return _source_label(activation.origin)
    return f"({activation.description})" if activation.description else ""


def _source_label(origin: PolicyOrigin) -> str:
    label = f"({origin.source}: {origin.key})"
    return f"{label}; reason: {origin.reason}" if origin.reason else label


def _policy_value(key: str, value: object) -> str:
    match value:
        case list() if key == "module_import_exemptions":
            return ", ".join(str(item) for item in value) or "none"
        case list():
            return ", ".join(f"{item}=True" for item in value) or "none"
        case dict() if key == "errors":
            return _error_policy(value)
        case dict():
            pairs = (f"{outside} -> {project}" for outside, project in value.items())
            return ", ".join(pairs) or "none"
        case _:
            return str(value)


def _error_policy(policy: dict[str, Any]) -> str:
    if policy["base"] is None:
        return "none"
    allowed = ", ".join(policy["allow"])
    return f"raise {policy['base']}" + (f"; allow {allowed}" if allowed else "")


def _header(briefing: Briefing, ctx: AnalysisContext) -> list[str]:
    target = briefing.target
    lines: list[str] = []
    match target.kind:
        case TargetKind.DOCUMENT:
            planned = " [planned]" if target.planned else ""
            lines.append(f"Document: {target.path}{planned}")
            if target.document is not None:
                lines.append(target.document.summary())
        case TargetKind.TEST:
            planned = " [planned]" if target.planned else ""
            lines.append(f"Test: {target.path}{planned}")
        case TargetKind.FEATURE:
            lines.append(f"Feature: {target.feature}   ({briefing.package})")
        case TargetKind.PROJECT:
            roots = ", ".join(ctx.config.project.root_packages)
            lines.append(f"Project: {roots}")
            if briefing.architecture.features:
                lines.append(f"Features: {', '.join(briefing.architecture.features)}")
        case _:
            planned = " [planned]" if target.planned else ""
            lines.append(f"Module: {target.module}   ({target.path}){planned}")
            lines.append(_placement(briefing))
    if (policy := briefing.sources.workspace) is not None:
        lines.append(f"Member: {policy.member}")
        source = policy.architecture
        label = "root" if policy.member == "." else "member"
        architecture = f"{source} ({label})" if source else "no local layout declared"
        lines.append(f"Architecture: {architecture}")
        lines.append(f"Rules: {' < '.join(policy.rules)}")
    return lines


def _placement(briefing: Briefing) -> str:
    feature = briefing.target.feature
    if briefing.feature_planned:
        feature = f"{feature} (planned)"
    match briefing.module_kind:
        case ModuleKind.SHARED:
            return "Kind: shared (importable by all features, must not import features)"
        case ModuleKind.COMPOSITION_ROOT:
            return "Kind: composition root (wires concrete implementations)"
        case ModuleKind.FEATURE if briefing.architecture.central:
            return (
                f"Kind: central module in layer {briefing.layer} "
                "(outside the features, must not import them)"
            )
        case ModuleKind.FEATURE if briefing.layer is not None:
            where = f"feature {feature}, " if feature else ""
            return f"Kind: {where}layer {briefing.layer}"
        case ModuleKind.FEATURE:
            return f"Kind: feature {feature}, outside any layer"
        case _:
            return "Kind: unclassified (outside features, layers, shared and composition root)"


def _layer_lines(briefing: Briefing) -> list[str]:
    name_width = max(len(layer.name) for layer in briefing.architecture.layers) + 2
    deps = {
        layer.name: " → " + (", ".join(layer.may_depend_on) or "(nothing)")
        for layer in briefing.architecture.layers
    }
    dep_width = max(len(text) for text in deps.values()) + 2
    exempt = (
        briefing.architecture.is_wiring
        or briefing.module_kind is ModuleKind.COMPOSITION_ROOT
    )
    lines = [
        "Layers (project defaults; this module may cross layer boundaries):"
        if exempt
        else "Layers:"
    ]
    for layer in briefing.architecture.layers:
        marker = "*" if layer.name == briefing.layer else " "
        row = f" {marker}{layer.name:<{name_width - 2}}{deps[layer.name]}"
        if layer.third_party is not None:
            row = f"{row:<{name_width + dep_width}}third-party: {layer.third_party}"
        lines.append(row.rstrip())
    return lines


def _wrap_tests(parts: tuple[str, ...], width: int = 88) -> list[str]:
    prefix = "Tests: "
    lines: list[str] = []
    current = prefix
    for index, part in enumerate(parts):
        text = part + ("," if index < len(parts) - 1 else "")
        candidate = text if current.strip() in ("", "Tests:") else f" {text}"
        if current != prefix and len(current) + len(candidate) > width:
            lines.append(current)
            current = " " * len(prefix) + text
        else:
            current += text if current == prefix else candidate
    lines.append(current)
    return lines


def _violation_line(briefing: Briefing) -> str:
    findings = briefing.findings
    if findings.analysis_error:
        return f"Current violations: unavailable ({findings.analysis_error})"
    parts = [
        f"{count} {label if count == 1 else label + 's'}"
        for label, count in (
            ("error", findings.errors),
            ("warning", findings.warnings),
            ("hint", findings.hints),
        )
        if count
    ]
    if not parts:
        return "Current violations: none"
    return f"Current violations: {', '.join(parts)} ({', '.join(findings.codes)})"
