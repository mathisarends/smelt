from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError
from smelt.config import load_config
from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions
from smelt.engine.check_run import run_check

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.analysis.workspace import WorkspaceMember
    from smelt.engine.inferred_config import InferredConfig


def inference_summary(
    inferred: InferredConfig, *, architecture: bool = True
) -> list[str]:
    lines = [f"root packages: {', '.join(inferred.root_packages)}"]
    if inferred.members:
        lines.append("workspace members:")
        lines.extend(f"  {_member_status(member)}" for member in inferred.members)
    if architecture:
        lines.extend(_architecture_summary(inferred))
    else:
        lines.append("architecture: not configured; add boundaries when needed")
    mirror = inferred.mirror
    if mirror is None:
        lines.append("tests: no test mirrors a module yet, mirroring is off")
    else:
        lines.append(
            f"tests: mirror {mirror.pattern} "
            f"({mirror.mirrored} of {mirror.total} test files already mirror)"
        )
        if mirror.name_clashes:
            lines.append(
                "mirror not enabled because pytest's default import mode would "
                f"load these test files under duplicate names: {', '.join(mirror.name_clashes)}. "
                "Add --import-mode=importlib to the pytest addopts or use distinct test module names."
            )
        elif mirror.draft_layout == "none":
            lines.append(
                "mirror not enabled because some discovered tests do not follow this layout"
            )
    return lines


def violation_summary(path: Path) -> str:
    try:
        outcome = run_check(load_config(path), CheckOptions(use_debt=False))
    except AnalysisError as exc:
        return f"Could not check the inferred config: {exc}"
    report = outcome.report
    errors = report.count(Severity.ERROR)
    warnings = report.count(Severity.WARNING)
    checked = sum(
        not getattr(rule, "enabled_by_default", False) for rule, _ in outcome.active
    )
    scope = (
        f"The inferred config checks {checked} rule{'s' * (checked != 1)} beyond the baseline"
        if checked
        else "The inferred config declares no policy and names no rule, so only the baseline checks run"
    )
    next_step = "`smelt rules --unconfigured` lists the rules left to decide."
    if not errors and not warnings:
        return f"{scope} and yields no violations. {next_step}"
    return (
        f"{scope} and yields {errors} error{'s' * (errors != 1)} and "
        f"{warnings} warning{'s' * (warnings != 1)}. Review {path.name}, then run "
        f"`smelt check`, or `smelt debt` to adopt incrementally. {next_step}"
    )


def _architecture_summary(inferred: InferredConfig) -> list[str]:
    lines = [
        "boundary coverage: direct imports only; third-party packages allowed (review layers.*.third_party and imports.transitive)"
    ]
    if inferred.features:
        lines.append(f"features: {', '.join(inferred.features)}")
    if inferred.layers:
        lines.append(
            "layers: "
            + ", ".join(f"{layer.name} ({layer.path})" for layer in inferred.layers)
        )
    else:
        lines.append("layers: none detected (see the commented example)")
    if inferred.shared:
        lines.append(f"shared: {', '.join(inferred.shared)}")
    lines.extend(_assembly_summary(inferred))
    if inferred.modules:
        lines.append(
            "central modules: "
            + ", ".join(
                f"{module} ({layer})" for module, layer in inferred.modules.items()
            )
        )
    if inferred.unclassified_roots:
        lines.append(
            f"no layer yet: {', '.join(inferred.unclassified_roots)} "
            "(use the intended layer's modules list)"
        )
    return lines


def _assembly_summary(inferred: InferredConfig) -> list[str]:
    lines: list[str] = []
    if inferred.composition_root:
        lines.append(f"composition root: {', '.join(inferred.composition_root)}")
    if inferred.wiring:
        lines.append(f"wiring: {', '.join(inferred.wiring)}")
    lines.extend(
        f"  {module}: {why}"
        for module, why in inferred.evidence.items()
        if module in inferred.composition_root or module in inferred.wiring
    )
    if inferred.candidates:
        lines.append(
            "composition-root candidates (commented out in the config, review):"
        )
        lines.extend(
            f"  {c.module} ({c.confidence} confidence, {c.reason}): {' → '.join(c.chain)}"
            for c in inferred.candidates
        )
    return lines


def _member_status(member: WorkspaceMember) -> str:
    if member.skipped:
        return f"{member.path}: skipped, {member.skipped}"
    labels = {name: f"{name} (namespace package)" for name in member.namespace}
    packages = ", ".join(labels.get(name, name) for name in member.packages)
    return f"{member.path}: {packages} in {member.source_root}"
