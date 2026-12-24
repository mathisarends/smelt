from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

from smelt.diagnostics.group_records import ImportCounts, SharedHelper
from smelt.diagnostics.groups import collapse_indirect, group_findings
from smelt.diagnostics.violation import Severity, Violation

from .condense import condense_coverage, condense_import_order
from .coverage import coverage_lines
from .finding import render_finding
from .style import (
    BOLD,
    SEVERITY_COLORS,
    TextStyle,
    plural,
    wrap,
)
from .summary import summary_line

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from smelt.diagnostics.group_records import FindingGroup
    from smelt.diagnostics.report import LineReader, Report


_TOP_EDGES = 5
_STATISTICS_THRESHOLD = 10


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
        TextStyle(color=color, compact=compact, statistics_by=by, verbose=verbose),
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
        TextStyle(color=False, concise=True, statistics_by=by, verbose=verbose),
        show_hints=show_hints,
        statistics=statistics,
    )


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
    lines.extend(_scope_lines(report))
    if not style.concise and any(v.usage_limited for v in shown):
        lines.append(
            "Usage limits: excluded files (including maintainer scripts), unselected "
            "packages and external/dynamic consumers were not assessed; review them before renaming."
        )
    lines.extend(coverage_lines(report, style))
    lines.append(summary_line(report, style, show_hints=show_hints))
    return "\n".join(lines) + "\n"


def _scope_lines(report: Report) -> list[str]:
    lines: list[str] = []
    if report.scope:
        lines.append(
            f"Scope: {', '.join(report.scope)} ({report.checked_files} analyzed source/test files)"
        )
    if report.comparison and report.comparison.staged:
        lines.append("Scope: staged Git index; new findings since the compared commit.")
    return lines


def _finding_blocks(
    shown: list[Violation],
    read_line: LineReader,
    style: TextStyle,
    *,
    caused: Mapping[str, int],
) -> tuple[list[str], dict[_Repair, int]]:
    groups: dict[tuple[str, int], FindingGroup] = {}
    for group in group_findings(shown):
        if isinstance(group.evidence, SharedHelper):
            column = group.evidence.column
            keys = [(finding, column) for finding in group.violations]
            groups.update(dict.fromkeys(keys, group))
    displayed = [
        (violation, groups.get(_helper_key(violation)))
        for violation in condense_import_order(condense_coverage(shown))
    ]
    ungrouped = [v for v, shared_group in displayed if shared_group is None]
    shared = _shared_repairs(ungrouped)
    rendered: set[str] = set()
    blocks: list[str] = []
    for violation, shared_group in displayed:
        helper = shared_group.evidence if shared_group is not None else None
        if shared_group is None or not isinstance(helper, SharedHelper):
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
        elif shared_group.key not in rendered:
            rendered.add(shared_group.key)
            common = replace(
                violation,
                expected=None,
                message=f"{helper.name} has no recognized deadline for {helper.operation} ({shared_group.count} affected tests)",
            )
            lines = [render_finding(common, read_line, style)]
            for test in helper.tests:
                lines.extend(
                    f"  Affected: {violation.path}:{line} {test.test} [{test.violation}]"
                    for line in test.call_lines
                )
            blocks.append("\n".join(lines))
    return blocks, shared


def _helper_key(violation: Violation) -> tuple[str, int]:
    location = (violation.expected or {}).get("operation_location", {})
    return violation.finding_id, location.get("column", 0)


class _Repair(NamedTuple):
    code: str
    hint: str


def _repeated_edges(violations: Sequence[Violation]) -> list[str]:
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


def _facades(violations: Sequence[Violation]) -> list[str]:
    groups = [
        (group, group.evidence)
        for group in group_findings(violations)
        if isinstance(group.evidence, ImportCounts) and group.kind == "facade"
    ]
    if not groups:
        return []
    width = len(str(groups[0][0].count))
    lines = ['Indirect findings by the module relaying them (JSON "groups"):']
    lines.extend(
        f"  {group.count:>{width}}x {group.key} ({', '.join(imports.edges or ())})"
        for group, imports in groups[:_TOP_EDGES]
    )
    if len(groups) > _TOP_EDGES:
        lines.append(f"  … {len(groups) - _TOP_EDGES} more")
    return lines


def _member_statistics(violations: Sequence[Violation]) -> str:
    counts = Counter(v.member or "<project>" for v in violations)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    width = len(str(ordered[0][1]))
    return "\n".join(f"{count:>{width}}  {member}" for member, count in ordered)


def _statistics(violations: Sequence[Violation], style: TextStyle) -> str:
    counts = Counter((v.code, v.rule, v.severity) for v in violations)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0]))
    width = len(str(ordered[0][1]))
    name_width = max(len(rule) for (_, rule, _), _ in ordered)
    return "\n".join(
        f"{count:>{width}}  {style(rule.ljust(name_width), BOLD)}  "
        + style(f"[{severity.value}]", SEVERITY_COLORS[severity])
        for (_, rule, severity), count in ordered
    )


def _shared_repairs(violations: Sequence[Violation]) -> dict[_Repair, int]:
    counts = Counter(_Repair(v.code, v.hint) for v in violations if v.hint)
    return {key: count for key, count in counts.items() if count > 1}


def _shared_repair_lines(shared: Mapping[_Repair, int], style: TextStyle) -> list[str]:
    lines = ["Repairs shared by several findings (shown once):"]
    for (code, hint), count in sorted(shared.items()):
        label, text = f"{code} ({count}x): ", " ".join(hint.split())
        lines.append(f"  {label}{text}" if style.concise else wrap(label, text))
    return lines
