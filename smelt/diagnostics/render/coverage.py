from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from smelt.diagnostics.coverage import CoverageReport
    from smelt.diagnostics.report import Report

    from .style import TextStyle


def coverage_lines(report: Report, style: TextStyle) -> list[str]:
    coverage = report.coverage
    if coverage is None or not (coverage.architecture_configured or coverage.strict):
        return []
    if coverage.complete and (style.concise or style.compact):
        return []
    state = "complete" if coverage.complete else "incomplete"
    label = (
        "Workspace policy coverage" if report.workspace_totals else "Policy coverage"
    )
    return [
        f"{label}: {state} ({coverage.mode}); "
        f"{coverage.uncovered} uncovered, {coverage.unclassified} unclassified sources",
        *(f"Coverage discovery: {error}" for error in coverage.discovery_errors),
    ]


def render_ignore_usage(coverage: CoverageReport | None) -> str:
    if coverage is None or not coverage.ignores:
        return ""
    lines = ["Ignored by policy:"]
    for entry in coverage.ignores:
        reason = f" — {entry.reason}" if entry.reason else ""
        lines.append(
            f"  {entry.source} {entry.key}: {entry.ignored} {entry.rule}"
            f" in {', '.join(entry.scope)}{reason}"
        )
    if (unjudged := coverage.unjudged_ignores) is not None:
        lines.append(
            "Not checked for being unused, because workspace members are missing"
            f" from the analysis: {', '.join(unjudged.entries)}"
        )
        lines.extend(f"  {member.path}: {member.reason}" for member in unjudged.members)
    return "\n".join(lines) + "\n"
