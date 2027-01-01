from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from smelt.analysis.context import AnalysisContext
from smelt.config import ConfigError

from .changes import resolve_comparison
from .native_core import Baseline, NativeRun, analyze
from .paths import missing_paths
from .project_context import attach_analysis
from .rules.selection import selected_codes

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig
    from smelt.diagnostics.report import Comparison
    from smelt.rules.base import RuleSet

    from .check import CheckOptions
    from .native_core import NativeAnalysis


@dataclass(frozen=True, slots=True)
class ProjectAnalysis:
    context: AnalysisContext
    result: NativeAnalysis
    comparison: Comparison | None


def analyze_project(
    loaded: LoadedConfig,
    rules: RuleSet,
    options: CheckOptions,
    *,
    context: AnalysisContext | None,
) -> ProjectAnalysis:
    ctx = _analysis_context(loaded, context)
    compared = _comparison(ctx, options) if options.changed else None
    result = _native_analysis(rules, loaded, options, compared=compared)
    attach_analysis(ctx, result)
    ctx.startup_loads = result.startup_loads
    if result.ownership_issues:
        raise ConfigError(result.ownership_issues, loaded.path.name)
    if issues := missing_paths(ctx):
        raise ConfigError(issues, loaded.path.name)
    ctx.files.observe(result.digests)
    return ProjectAnalysis(ctx, result, compared[1] if compared else None)


def _native_analysis(
    rules: RuleSet,
    loaded: LoadedConfig,
    options: CheckOptions,
    *,
    compared: tuple[Path, Comparison] | None,
) -> NativeAnalysis:
    revision = compared[1].revision if compared else None
    run = NativeRun(
        domain=options.domain,
        select=selected_codes(rules.checked_in(options.domain), options.select),
        strict_coverage=options.strict_coverage,
        configuration_findings=not (options.paths or options.changed or options.staged),
        baseline=(Baseline(compared[0], revision) if compared and revision else None),
    )
    return analyze(loaded, run)


def _analysis_context(
    loaded: LoadedConfig, context: AnalysisContext | None
) -> AnalysisContext:
    if context is not None and context.config == loaded.config:
        return context
    return AnalysisContext(loaded.root, loaded.config, store=loaded.source)


def _comparison(ctx: AnalysisContext, options: CheckOptions) -> tuple[Path, Comparison]:
    if options.comparison is not None and options.repository_root is not None:
        repository, comparison = options.repository_root, options.comparison
    else:
        repository, comparison = resolve_comparison(
            options.comparison_root or ctx.root,
            options.base,
            repository=options.repository_root,
        )
    if options.staged:
        comparison = replace(comparison, staged=True)
    return repository, comparison
