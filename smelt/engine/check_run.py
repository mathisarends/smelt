from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from smelt.config import ConfigError
from smelt.diagnostics.comparison import new_findings
from smelt.rules.registry import build_rule_set

from .check import CheckOutcome
from .check_report import build_report
from .paths import validate_scope
from .project_analysis import analyze_project
from .rules.selection import active_rules
from .rules.settings import RuleSettings
from .snippets import read_quoted_sources, snippet_reader

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.config import LoadedConfig

    from .check import CheckOptions

_COVERAGE = "architecture/uncovered-source"


def run_check(
    loaded: LoadedConfig,
    options: CheckOptions,
    *,
    context: AnalysisContext | None = None,
) -> CheckOutcome:
    try:
        return _run_check(loaded, options, context=context)
    except ConfigError as exc:
        explained = loaded.explain_error(exc)
        if explained is exc:
            raise
        raise explained from exc


def _run_check(
    loaded: LoadedConfig,
    options: CheckOptions,
    *,
    context: AnalysisContext | None,
) -> CheckOutcome:
    if options.strict_coverage and not loaded.config.strict_coverage:
        loaded = replace(loaded, config=loaded.config.with_strict_coverage())
    rules = build_rule_set(loaded, lazy=True)
    active = active_rules(rules, loaded, select=options.select, domain=options.domain)
    project = analyze_project(loaded, rules, options, context=context)
    ctx = project.context
    settings = RuleSettings(rules, loaded)
    settings.validate_packages(ctx)
    if options.paths:
        validate_scope(ctx, options.paths)
    unfiltered = project.result.analysis.violations
    assessed = [v for v in unfiltered if v.code != _COVERAGE]
    baseline = project.result.baseline
    if baseline is not None:
        read_quoted_sources(ctx, assessed)
        assessed = new_findings(baseline, assessed, snippet_reader(ctx))
    shown = (
        *(v for v in unfiltered if v.code == _COVERAGE),
        *(v for v in assessed if options.includes(v.path)),
    )
    report = build_report(
        settings,
        options,
        project,
        findings=shown,
        active=active,
    )
    return CheckOutcome(report, ctx, rules, tuple(active))
