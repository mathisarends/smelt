from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from smelt.diagnostics.fixes import Applicability
from smelt.diagnostics.violation import Severity

from .style import GREEN, RED, YELLOW, plural

if TYPE_CHECKING:
    from collections.abc import Sequence

    from smelt.diagnostics.report import Report
    from smelt.diagnostics.violation import Violation

    from .style import TextStyle


def summary_line(report: Report, style: TextStyle, *, show_hints: bool) -> str:
    errors = report.count(Severity.ERROR)
    warnings = report.count(Severity.WARNING)
    hints = report.count(Severity.HINT)
    hint_text = plural(hints, "hint")
    if not show_hints and any(v.severity is Severity.HINT for v in report.violations):
        hint_text += " (use --show-hints)"
    tail = [*_totals(report, style), *fixable_summary(report.violations)]
    if report.skipped:
        label = f"Not evaluated · {report.skipped.rule} · {report.skipped.reason.replace('_', ' ')}"
        if not (errors or warnings or hints):
            return " · ".join([label, *tail])
        tail.append(label)
    if errors == 0 and warnings == 0:
        parts = [_clean_label(report, style, hints)]
        if hints:
            parts.append(hint_text)
        return " · ".join([*parts, *tail])
    mark = style("✗", RED) if report.failed else style("!", YELLOW)
    indirect = Counter(v.severity for v in report.violations if v.is_transitive)
    counts: list[str] = []
    for severity, total, word in (
        (Severity.ERROR, errors, "error"),
        (Severity.WARNING, warnings, "warning"),
    ):
        count = plural(total, word)
        if indirect[severity]:
            count += f" ({total - indirect[severity]} direct)"
        counts.append(count)
    return f"{mark} " + " · ".join([*counts, hint_text, *tail])


def fixable_summary(violations: Sequence[Violation]) -> list[str]:
    counts = Counter(v.fix.applicability for v in violations if v.fix)
    safe, unsafe = counts[Applicability.SAFE], counts[Applicability.UNSAFE]
    suggested = counts[Applicability.DISPLAY]
    parts: list[str] = []
    if safe and unsafe:
        parts.append(f"{safe} fixable with --fix, {unsafe} more with --unsafe-fixes")
    elif safe:
        parts.append(f"{safe} fixable with --fix")
    elif unsafe:
        parts.append(f"{unsafe} fixable with --fix --unsafe-fixes")
    if suggested:
        parts.append(f"{plural(suggested, 'suggestion')} with --diff --suggestions")
    return parts


def _totals(report: Report, style: TextStyle) -> list[str]:
    totals: list[str] = []
    if report.suppressed:
        totals.append(f"{report.suppressed} suppressed")
    if report.ignored:
        totals.append(f"{report.ignored} ignored by policy")
    if report.in_debt:
        totals.append(f"{report.in_debt} in debt")
    totals.append(plural(report.modules, "module"))
    coverage = report.coverage
    strict_coverage_complete = coverage and coverage.complete and coverage.strict
    if style.compact and strict_coverage_complete:
        totals.append("strict coverage complete")
    scope = " in workspace" if report.workspace_totals else ""
    return [f"{total}{scope}" for total in totals]


def _clean_label(report: Report, style: TextStyle, hints: int) -> str:
    if not style.compact:
        checks = " ".join(style(f"✓ {c.value}", GREEN) for c in report.categories)
        return checks or style("✓ nothing to check", GREEN)
    if hints:
        return style("No errors or warnings", GREEN)
    if not report.rules:
        return "No active checks"
    return style("No new findings" if report.comparison else "No findings", GREEN)
