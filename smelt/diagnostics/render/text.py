from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple

from smelt.diagnostics.fixes import Applicability
from smelt.diagnostics.groups import collapse_indirect, group_findings, is_transitive
from smelt.diagnostics.render.condense import condense_coverage, condense_import_order
from smelt.diagnostics.render.finding import render_finding
from smelt.diagnostics.render.style import (
    BOLD,
    GREEN,
    RED,
    SEVERITY_COLORS,
    YELLOW,
    TextStyle,
    plural,
    wrap,
)
from smelt.diagnostics.violation import Severity, Violation

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.diagnostics.report import LineReader, Report


def render_text(  # noqa: PLR0913 - CLI rendering options
    report: Report,
    read_line: LineReader,
    *,
    color: bool = False,
    compact: bool = False,
    show_hints: bool = False,
    statistics: bool = False,
    by: str = "rule",
    verbose: bool = False,
) -> str:
    return _render(
        report,
        read_line,
        TextStyle(color, compact=compact, statistics_by=by, verbose=verbose),
        show_hints=show_hints,
        statistics=statistics,
    )


def render_concise(
    report: Report,
    *,
    show_hints: bool = False,
    statistics: bool = False,
    by: str = "rule",
    verbose: bool = False,
) -> str:
    return _render(
        report,
        lambda _path, _line: "",
        TextStyle(False, concise=True, statistics_by=by, verbose=verbose),
        show_hints=show_hints,
        statistics=statistics,
    )


def render_ignore_usage(coverage: Mapping[str, Any] | None) -> str:
    entries = (coverage or {}).get("ignores")
    if not entries:
        return ""
    lines = ["Ignored by policy:"]
    for entry in entries:
        scope = ", ".join([*entry["paths"], *entry["modules"]])
        reason = f" — {entry['reason']}" if entry["reason"] else ""
        lines.append(
            f"  {entry['source']} {entry['key']}: {entry['ignored']} {entry['rule']}"
            f" in {scope}{reason}"
        )
    if unjudged := (coverage or {}).get("unjudged_ignores"):
        lines.append(
            "Not checked for being unused, because workspace members are missing"
            f" from the analysis: {', '.join(unjudged['entries'])}"
        )
        lines.extend(
            f"  {member['path']}: {member['reason']}" for member in unjudged["members"]
        )
    return "\n".join(lines) + "\n"


def fixable_summary(violations: list[Violation]) -> list[str]:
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


_TOP_EDGES = 5
_STATISTICS_THRESHOLD = 10


def _render(
    report: Report,
    read_line: LineReader,
    style: TextStyle,
    *,
    show_hints: bool,
    statistics: bool,
) -> str:
    shown = [
        violation
        for violation in report.violations
        if show_hints or violation.severity is not Severity.HINT
    ]
    listed, caused = collapse_indirect(shown, verbose=style.verbose)
    blocks: list[str] = [
        f"{diagnostic.severity.value}: {diagnostic.path}: {diagnostic.key}: {diagnostic.message}"
        for diagnostic in report.configuration_diagnostics
    ]
    shared: dict[_Repair, int] = {}
    if not statistics:
        findings, shared = _finding_blocks(listed, read_line, style, caused=caused)
        blocks.extend(findings)
    lines = [("\n" if style.concise else "\n\n").join(blocks)] if blocks else []
    if blocks:
        lines.append("")
    if shared:
        lines.extend([*_shared_repair_lines(shared, style), ""])
    edges = _repeated_edges(shown)
    if edges:
        lines.extend([*edges, ""])
    facades = _facades(listed)
    if facades:
        lines.extend([*facades, ""])
    codes = {violation.code for violation in shown}
    many_rules = len(codes) > 1
    if statistics and report.violations:
        lines.extend(
            [
                _member_statistics(report.violations)
                if style.statistics_by == "member"
                else _statistics(report.violations, style),
                "",
            ]
        )
    elif len(shown) > _STATISTICS_THRESHOLD and many_rules:
        lines.extend([_statistics(shown, style), ""])
    if report.scope:
        lines.append(
            f"Scope: {', '.join(report.scope)} ({report.checked_files} analyzed source/test files)"
        )
    if report.comparison and report.comparison.get("mode") == "staged":
        lines.append("Scope: staged Git index; new findings since the compared commit.")
    if not style.concise and any((v.expected or {}).get("usage_scope") for v in shown):
        lines.append(
            "Usage limits: excluded files (including maintainer scripts), unselected "
            "packages and external/dynamic consumers were not assessed; review them before renaming."
        )
    coverage = report.coverage or {}
    attention = (
        coverage.get("architecture_configured", True)
        or coverage.get("mode") == "strict"
    )
    hide_complete = style.concise or style.compact
    if (
        "complete" in coverage
        and attention
        and not (hide_complete and coverage["complete"])
    ):
        counts = coverage.get("counts", {})
        state = "complete" if coverage["complete"] else "incomplete"
        label = (
            "Workspace policy coverage"
            if report.workspace_totals
            else "Policy coverage"
        )
        lines.append(
            f"{label}: {state} ({coverage.get('mode', 'configured')}); "
            f"{counts.get('uncovered', 0)} uncovered, {counts.get('unclassified', 0)} unclassified sources"
        )
        lines.extend(
            f"Coverage discovery: {error}"
            for error in coverage.get("discovery_errors", [])
        )
    lines.append(_summary(report, style, show_hints=show_hints))
    return "\n".join(lines) + "\n"


def _finding_blocks(
    shown: list[Violation],
    read_line: LineReader,
    style: TextStyle,
    *,
    caused: Mapping[str, int],
) -> tuple[list[str], dict[_Repair, int]]:
    groups = {
        (finding, group["location"]["column"]): group
        for group in group_findings(shown)
        if group["kind"] == "shared_helper"
        for finding in group["violations"]
    }
    displayed = [
        (violation, groups.get(_helper_key(violation)))
        for violation in condense_import_order(condense_coverage(shown))
    ]
    ungrouped = [v for v, group in displayed if group is None]
    shared = _shared_repairs(ungrouped)
    rendered: set[str] = set()
    blocks: list[str] = []
    for violation, group in displayed:
        if group is None:
            block = render_finding(
                violation,
                read_line,
                style,
                show_hint=_Repair(violation.code, violation.hint or "") not in shared,
            )
            count = caused.get(violation.finding_id, 0)
            if count:
                block += f"\n  +{plural(count, 'indirect finding')} through this import (--verbose lists them)"
            blocks.append(block)
        elif group["key"] not in rendered:
            rendered.add(group["key"])
            common = replace(
                violation,
                expected=None,
                message=f"{group['helper']['name']} has no recognized deadline for {group['operation']} ({group['count']} affected tests)",
            )
            lines = [render_finding(common, read_line, style)]
            lines.extend(
                f"  Affected: {violation.path}:{line} {test['test']} [{test['violation']}]"
                for test in group["affected_tests"]
                for line in test["call_lines"]
            )
            blocks.append("\n".join(lines))
    return blocks, shared


def _helper_key(violation: Violation) -> tuple[str, object]:
    location = (violation.expected or {}).get("operation_location", {})
    return violation.finding_id, location.get("column")


class _Repair(NamedTuple):
    code: str
    hint: str


def _repeated_edges(violations: list[Violation]) -> list[str]:
    counts = Counter((v.code, v.edge) for v in violations if v.edge)
    repeated = sorted(
        ((count, code, edge) for (code, edge), count in counts.items() if count > 1),
        key=lambda item: (-item[0], item[1], item[2]),
    )
    if not repeated:
        return []
    width = len(str(repeated[0][0]))
    lines = ['Repeated dependency edges (often one decision or fix each; JSON "edge"):']
    lines.extend(
        f"  {count:>{width}}x {code} {edge}"
        for count, code, edge in repeated[:_TOP_EDGES]
    )
    if len(repeated) > _TOP_EDGES:
        lines.append(f"  … {len(repeated) - _TOP_EDGES} more")
    return lines


def _facades(violations: list[Violation]) -> list[str]:
    groups = [g for g in group_findings(violations) if g["kind"] == "facade"]
    if not groups:
        return []
    width = len(str(groups[0]["count"]))
    lines = ['Indirect findings by the module relaying them (JSON "groups"):']
    lines.extend(
        f"  {g['count']:>{width}}x {g['key']} ({', '.join(g['edges'])})"
        for g in groups[:_TOP_EDGES]
    )
    if len(groups) > _TOP_EDGES:
        lines.append(f"  … {len(groups) - _TOP_EDGES} more")
    return lines


def _member_statistics(violations: list[Violation]) -> str:
    counts = Counter(v.member or "<project>" for v in violations)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    width = len(str(ordered[0][1]))
    return "\n".join(f"{count:>{width}}  {member}" for member, count in ordered)


def _statistics(violations: list[Violation], style: TextStyle) -> str:
    counts = Counter((v.code, v.rule, v.severity) for v in violations)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0]))
    width = len(str(ordered[0][1]))
    name_width = max(len(rule) for (_, rule, _), _ in ordered)
    return "\n".join(
        f"{count:>{width}}  {style(rule.ljust(name_width), BOLD)}  "
        + style(f"[{severity.value}]", SEVERITY_COLORS[severity])
        for (_, rule, severity), count in ordered
    )


def _shared_repairs(violations: list[Violation]) -> dict[_Repair, int]:
    counts = Counter(_Repair(v.code, v.hint) for v in violations if v.hint)
    return {key: count for key, count in counts.items() if count > 1}


def _shared_repair_lines(shared: Mapping[_Repair, int], style: TextStyle) -> list[str]:
    lines = ["Repairs shared by several findings (shown once):"]
    for (code, hint), count in sorted(shared.items()):
        label, text = f"{code} ({count}x): ", " ".join(hint.split())
        lines.append(f"  {label}{text}" if style.concise else wrap(label, text))
    return lines


def _summary(report: Report, style: TextStyle, *, show_hints: bool) -> str:
    errors = report.count(Severity.ERROR)
    warnings = report.count(Severity.WARNING)
    hints = report.count(Severity.HINT)
    hint_text = plural(hints, "hint")
    if not show_hints and any(v.severity is Severity.HINT for v in report.violations):
        hint_text += " (use --show-hints)"
    tail: list[str] = []
    scope = " in workspace" if report.workspace_totals else ""
    if report.suppressed:
        tail.append(f"{report.suppressed} suppressed{scope}")
    if report.ignored:
        tail.append(f"{report.ignored} ignored by policy{scope}")
    if report.in_debt:
        tail.append(f"{report.in_debt} in debt{scope}")
    tail.append(plural(report.modules, "module") + scope)
    if (
        style.compact
        and report.coverage
        and report.coverage.get("complete")
        and report.coverage.get("mode") == "strict"
    ):
        tail.append(f"strict coverage complete{scope}")
    tail.extend(fixable_summary(report.violations))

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
    indirect = Counter(v.severity for v in report.violations if is_transitive(v))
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


def _clean_label(report: Report, style: TextStyle, hints: int) -> str:
    if not style.compact:
        checks = " ".join(style(f"✓ {c.value}", GREEN) for c in report.categories)
        return checks or style("✓ nothing to check", GREEN)
    if hints:
        return style("No errors or warnings", GREEN)
    if not report.rules:
        return "No active checks"
    return style("No new findings" if report.comparison else "No findings", GREEN)
