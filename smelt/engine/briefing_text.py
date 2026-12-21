from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING, Any

from smelt.diagnostics.violation import Category
from smelt.engine.briefing import TargetKind
from smelt.model import ModuleKind

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.engine.briefing import Briefing


def render_briefing(briefing: Briefing, ctx: AnalysisContext) -> str:
    lines = _header(briefing, ctx)
    lines.extend(
        f"Configuration warning: {warning}"
        for warning in briefing.configuration_warnings
    )
    lines.extend(
        f"Dropped entries: {item.summary()}" for item in briefing.dropped_entries
    )
    lines.append("")
    if briefing.target.kind in (TargetKind.TEST, TargetKind.DOCUMENT):
        lines.extend(_rule_lines(briefing))
        lines.extend(("", _violation_line(briefing)))
        return "\n".join(lines) + "\n"
    lines.append(
        textwrap.fill(
            briefing.boundary_policy,
            width=88,
            initial_indent="Policy: ",
            subsequent_indent="        ",
        )
    )
    coverage = briefing.coverage
    if (assignment := briefing.layer_assignment) is not None:
        lines.append(
            f"Layer assignment: {assignment['source']} {assignment['key']} "
            f"(matches {assignment['prefix']})"
        )
    lines.append(
        textwrap.fill(
            f"Coverage: {coverage.get('mode', 'configured')}; "
            + (
                f"{coverage['status']}. {coverage.get('reason', '')}"
                if "status" in coverage
                else f"{'complete' if coverage.get('complete') else 'incomplete'} policy assignment for {coverage.get('files', 0)} source files."
            ),
            width=88,
        )
    )
    lines.append(
        "Imports: direct and transitive dependencies checked (layers, features, shared, composition roots, third-party)"
        if briefing.transitive
        else "Imports: direct only (indirect chains require architecture.import_graph.transitive: true)"
    )
    lines.extend(briefing.import_policies.lines())
    lines.extend(_contract_lines(briefing))
    if briefing.type_checking_cycles != "include":
        lines.append(f"Type-checking cycle edges: {briefing.type_checking_cycles}")
    lines.append("")
    if briefing.module_kind is ModuleKind.UNCLASSIFIED:
        lines.extend((*_wrap_tests(briefing.tests), "", _violation_line(briefing)))
        return "\n".join(lines) + "\n"
    if briefing.layers:
        lines.extend(_layer_lines(briefing))
    if briefing.cross_feature is not None:
        lines.append(f"Cross-feature:    {briefing.cross_feature}")
    if briefing.shared:
        lines.append(
            f"Shared:           {', '.join(briefing.shared)} (must not import features)"
        )
    if briefing.composition_root:
        lines.append(f"Composition root: {', '.join(briefing.composition_root)}")
    if briefing.wiring:
        lines.append(f"Wiring:           {', '.join(briefing.wiring)}")
    lines.extend(("", *_wrap_tests(briefing.tests), "", _violation_line(briefing)))
    return "\n".join(lines) + "\n"


def _contract_lines(briefing: Briefing) -> list[str]:
    lines = _rule_lines(briefing)
    lines.extend(
        f"File naming: {key}: {value}"
        for key, value in sorted(briefing.file_naming.items())
    )
    lines.extend(
        f"Canonical export: {symbol} -> {export}"
        for symbol, export in sorted(briefing.canonical_exports.items())
    )
    if briefing.type_dispatch_policy:
        policy = briefing.type_dispatch_policy
        lines.append(
            f"Type dispatch: {policy['style']} from {policy['min_branches']} branches {_source_label(briefing.style['type_dispatch'])}"
        )
    if briefing.test_policy:
        tests = briefing.test_policy
        if (
            tests.get("forbidden_mock_paths")
            or tests.get("max_patches_per_test") is not None
        ):
            lines.append(
                f"Test quality: path/patch policies; mocks forbidden in {tests['forbidden_mock_paths']}; maximum patches {tests['max_patches_per_test']}; excluded {tests['quality_exclude']}"
            )
    if briefing.ordering_policy:
        policy = briefing.ordering_policy
        lines.append(
            f"Definition ordering options {_source_label(briefing.style['ordering'])}; module: {', '.join(policy['module'])}; class: {', '.join(policy['class'])}"
        )
    minimum = briefing.python_target.get("minimum")
    if minimum:
        lines.append(f"Minimum Python: {minimum} ({briefing.python_target['source']})")
    for contract in briefing.contracts:
        if not _describes_package_api(contract):
            continue
        required = ", ".join(contract["required"]) or "none"
        public = contract["public"]
        entry_points = (
            "unrestricted"
            if public is None
            else ", ".join(public) or "none (private package)"
        )
        lines.append(f"Package API {contract['name']} ({contract['package']}):")
        lines.append(f"  Required: {required}")
        lines.append(f"  Public: {entry_points}")
        if contract["target_public"] is not None:
            visibility = "public" if contract["target_public"] else "private"
            lines.append(
                f"  Target: {visibility} to callers outside {contract['package']}"
            )
        missing = sorted(set(contract["missing"] + contract["missing_public"]))
        if missing:
            lines.append(f"  Missing: {', '.join(missing)}")
        if "min_imports_to_bundle" in contract:
            lines.append(
                f"  Bundling hint: from {contract['min_imports_to_bundle']} distinct modules per outside caller"
            )
        if "min_importers_to_export" in contract:
            lines.append(
                f"  Export hint: from {contract['min_importers_to_export']} outside importers per name; count tests: {contract['count_tests']}"
            )
        lines.extend(
            f"  Public by design: {', '.join(entry['names'])}; reason: {entry['reason']}"
            for entry in contract.get("public_symbols", ())
        )
    lines.extend(
        f"Style {name}: {_policy_value(name, entry['value'])} {_source_label(entry)}"
        for name, entry in briefing.style.items()
        if name not in {"imports", "ordering", "type_dispatch"}
    )

    if briefing.import_style:
        style = briefing.import_style
        lines.append(
            f"Import style: {style['style']}, maximum relative level {style['max_relative_level']} {_source_label(briefing.style['imports'])}"
        )
    return lines


def _rule_lines(briefing: Briefing) -> list[str]:
    return [
        f"Rule: {name}: {detail['severity']} {_source_label(detail)}".rstrip()
        for name, detail in briefing.rule_details.items()
        if (detail["severity"] != "off" or detail.get("reason"))
        and (
            briefing.target.kind in (TargetKind.PROJECT, TargetKind.TEST)
            or (detail["scope"] != "test" and detail["family"] != Category.META)
        )
    ]


def _source_label(entry: dict[str, Any]) -> str:
    source = entry.get("source")
    key = entry.get("key")
    reason = entry.get("reason")
    description = entry.get("description")
    origin = ""
    if source:
        origin = f"({source}: {key})"
    elif description:
        origin = f"({description})"
    return f"{origin}; reason: {reason}" if reason else origin


def _describes_package_api(contract: dict[str, Any]) -> bool:
    return bool(
        contract["required"]
        or contract["public"] is not None
        or "min_imports_to_bundle" in contract
        or "min_importers_to_export" in contract
        or "public_symbols" in contract
    )


def _policy_value(key: str, value: object) -> str:
    if key == "module_import_exemptions" and isinstance(value, list):
        return ", ".join(str(item) for item in value) or "none"
    if key == "errors" and isinstance(value, dict):
        return _error_policy(value)
    if isinstance(value, list):
        return ", ".join(f"{item}=True" for item in value) or "none"
    if isinstance(value, dict):
        pairs = (f"{outside} -> {project}" for outside, project in value.items())
        return ", ".join(pairs) or "none"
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
            if briefing.features:
                lines.append(f"Features: {', '.join(briefing.features)}")
        case _:
            planned = " [planned]" if target.planned else ""
            lines.append(f"Module: {target.module}   ({target.path}){planned}")
            lines.append(_placement(briefing))
    if (policy := briefing.workspace_policy) is not None:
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
        case ModuleKind.FEATURE if briefing.central:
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
    name_width = max(len(layer.name) for layer in briefing.layers) + 2
    deps = {
        layer.name: " → " + (", ".join(layer.may_depend_on) or "(nothing)")
        for layer in briefing.layers
    }
    dep_width = max(len(text) for text in deps.values()) + 2
    exempt = briefing.is_wiring or briefing.module_kind is ModuleKind.COMPOSITION_ROOT
    lines = [
        "Layers (project defaults; this module may cross layer boundaries):"
        if exempt
        else "Layers:"
    ]
    for layer in briefing.layers:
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
    if briefing.analysis_error:
        return f"Current violations: unavailable ({briefing.analysis_error})"
    counts = briefing.violations
    parts = [
        f"{count} {label if count == 1 else label + 's'}"
        for label, count in (
            ("error", counts.get("errors", 0)),
            ("warning", counts.get("warnings", 0)),
            ("hint", counts.get("hints", 0)),
        )
        if count
    ]
    if not parts:
        return "Current violations: none"
    return f"Current violations: {', '.join(parts)} ({', '.join(briefing.violation_codes)})"
