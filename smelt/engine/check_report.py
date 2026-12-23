from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.diagnostics.report import ConfigurationDiagnostic, Report
from smelt.diagnostics.violation import Category, Severity, Violation

from .paths import project_paths
from .rules.selection import rule_meta, skipped_rule

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from smelt.config import LoadedConfig
    from smelt.rules.base import RuleContract

    from .check import CheckOptions
    from .known_findings import DebtComparison
    from .project_analysis import ProjectAnalysis
    from .rules.settings import RuleSettings

_CATEGORY_ORDER = [category for category in Category if category is not Category.META]


def build_report(
    settings: RuleSettings,
    options: CheckOptions,
    project: ProjectAnalysis,
    *,
    findings: DebtComparison,
    active: list[tuple[RuleContract, Severity]],
) -> Report:
    analyzed = project.result.analysis
    categories = {rule.category for rule, _ in active}
    checked_files = sum(options.includes(path) for path in analyzed.paths)
    coverage = analyzed.coverage
    if not options.show_coverage:
        coverage = coverage.without_inventory()
    return Report(
        violations=tuple(sorted(findings.violations, key=Violation.sort_key)),
        modules=analyzed.modules,
        categories=tuple(c for c in _CATEGORY_ORDER if c in categories),
        rules=tuple(rule_meta(rule) for rule, _ in active),
        skipped=skipped_rule(settings, options.select, active),
        fail_on=options.fail_on,
        suppressed=analyzed.suppressed,
        ignored=analyzed.ignored,
        in_debt=findings.in_debt,
        scope=options.paths,
        checked_files=checked_files,
        comparison=project.comparison,
        coverage=coverage,
        project=project_paths(settings.loaded),
        configuration_diagnostics=tuple(
            _configuration_diagnostics(settings.loaded, analyzed.configuration_warnings)
        ),
    )


def _configuration_diagnostics(
    loaded: LoadedConfig, warnings: tuple[Mapping[str, str], ...]
) -> Iterator[ConfigurationDiagnostic]:
    for issue in loaded.warnings:
        yield ConfigurationDiagnostic(
            issue.source or loaded.path.name, issue.path, issue.message
        )
    for warning in warnings:
        yield ConfigurationDiagnostic(
            warning["source"], warning["key"], warning["message"]
        )
