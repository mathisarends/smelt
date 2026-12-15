from __future__ import annotations

import itertools
import posixpath
import textwrap
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple

from smelt.diagnostics.fixes import Applicability
from smelt.diagnostics.groups import collapse_indirect, group_findings, is_transitive
from smelt.diagnostics.render.evidence import format_value, machine_only
from smelt.diagnostics.violation import Severity, Violation

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.diagnostics.report import LineReader, Report

_WIDTH = 88
_TOP_EDGES = 5
_COLORS = {
    Severity.ERROR: "\x1b[31m",
    Severity.WARNING: "\x1b[33m",
    Severity.HINT: "\x1b[36m",
}


def render_text(  # noqa: PLR0913 - CLI rendering options
    report: Report,
    read_line: LineReader,
    *,
    color: bool = False,
    show_hints: bool = False,
    statistics: bool = False,
    by: str = "rule",
    verbose: bool = False,
) -> str:
    """The text report; `verbose` lists the indirect findings a direct one causes."""
    return _render(
        report,
        read_line,
        _Style(color, statistics_by=by, verbose=verbose),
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
        _Style(False, concise=True, statistics_by=by, verbose=verbose),
        show_hints=show_hints,
        statistics=statistics,
    )


def render_ignore_usage(coverage: Mapping[str, Any] | None) -> str:
    """How many findings each YAML ``ignore`` entry hid, with its reason.

    Empty when the configuration has no ``ignore`` entry.
    """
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
    return "\n".join(lines) + "\n"


def fixable_summary(violations: list[Violation]) -> list[str]:
    """How many findings `--fix`, `--unsafe-fixes` and `--suggestions` cover."""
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
        parts.append(f"{_plural(suggested, 'suggestion')} with --diff --suggestions")
    return parts


def _render(
    report: Report,
    read_line: LineReader,
    style: _Style,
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
        # Counts plan the work, so they include hints that are not listed.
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
    if (
        report.coverage is not None
        and "complete" in report.coverage
        # Concise output reports coverage only when it needs attention.
        and not (style.concise and report.coverage["complete"])
        and (
            report.coverage.get("architecture_configured", True)
            or report.coverage.get("mode") == "strict"
        )
    ):
        coverage = report.coverage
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
    style: _Style,
    *,
    caused: Mapping[str, int],
) -> tuple[list[str], dict[_Repair, int]]:
    """Rendered findings and the repairs they share, which are listed once."""
    groups = {
        (finding, group["location"]["column"]): group
        for group in group_findings(shown)
        if group["kind"] == "shared_helper"
        for finding in group["violations"]
    }
    displayed = [
        (violation, groups.get(_helper_key(violation)))
        for violation in _group_ordering(_group_unclassified(shown))
    ]
    ungrouped = [v for v, group in displayed if group is None]
    shared = _shared_repairs(ungrouped)
    rendered: set[str] = set()
    blocks: list[str] = []
    for violation, group in displayed:
        if group is None:
            block = _render_violation(
                violation,
                read_line,
                style,
                show_hint=_Repair(violation.code, violation.hint or "") not in shared,
            )
            count = caused.get(violation.finding_id, 0)
            if count:
                block += f"\n  +{_plural(count, 'indirect finding')} through this import (--verbose lists them)"
            blocks.append(block)
        elif group["key"] not in rendered:
            rendered.add(group["key"])
            common = replace(
                violation,
                expected=None,
                message=f"{group['helper']['name']} has no recognized deadline for {group['operation']} ({group['count']} affected tests)",
            )
            lines = [_render_violation(common, read_line, style)]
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


def _group_ordering(violations: list[Violation]) -> list[Violation]:
    groups: dict[tuple[str | None, str], list[Violation]] = {}
    for violation in violations:
        if (
            violation.code == "layout/definition-order"
            and (violation.expected or {}).get("scope") == "module"
            and violation.message
            in {
                "imports appear after later definition groups",
                "future-imports appear after later definition groups",
            }
        ):
            groups.setdefault((violation.path, violation.message), []).append(violation)
    result: list[Violation] = []
    for violation in violations:
        group = groups.get((violation.path, violation.message), [])
        if violation.code != "layout/definition-order" or len(group) <= 1:
            result.append(violation)
        elif violation is group[0]:
            affected = ", ".join(str(v.line) for v in group)
            result.append(
                replace(
                    violation,
                    message=f"{violation.message} (lines {affected})",
                )
            )
    return result


_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_GREEN = "\x1b[32m"
_RED = "\x1b[31m"
_YELLOW = "\x1b[33m"
_RESET = "\x1b[0m"
# Longer listings end with a per-rule breakdown so the overview survives scrolling.
_STATISTICS_THRESHOLD = 10


class _Repair(NamedTuple):
    code: str
    hint: str


class _Style:
    def __init__(
        self,
        color: bool,
        *,
        concise: bool = False,
        statistics_by: str = "rule",
        verbose: bool = False,
    ) -> None:
        self.statistics_by = statistics_by
        self._color = color
        self.concise = concise
        self.verbose = verbose

    def __call__(self, text: str, *codes: str) -> str:
        if not self._color or not codes:
            return text
        return "".join(codes) + text + _RESET


def _group_unclassified(violations: list[Violation]) -> list[Violation]:
    groups: dict[tuple[str, Severity, str | None], list[Violation]] = {}
    for violation in violations:
        if (
            violation.code
            in ("architecture/unclassified-module", "architecture/uncovered-source")
            and violation.path
        ):
            groups.setdefault(
                (violation.code, violation.severity, violation.hint), []
            ).append(violation)
    result: list[Violation] = []
    for violation in violations:
        if (
            violation.code
            not in ("architecture/unclassified-module", "architecture/uncovered-source")
            or not violation.path
        ):
            result.append(violation)
            continue
        group = groups[(violation.code, violation.severity, violation.hint)]
        if violation is not group[0]:
            continue
        if len(group) > 1:
            paths = [v.path for v in group if v.path]
            directory = posixpath.commonpath(paths)
            grouped = replace(
                violation,
                path=directory,
                message=f"{len(group)} source files have incomplete policy coverage; --format json lists individual paths"
                if violation.code == "architecture/uncovered-source"
                else f"{len(group)} modules have no architecture classification; --format json lists individual paths",
            )
            result.append(grouped)
        else:
            result.append(violation)
    return result


def _repeated_edges(violations: list[Violation]) -> list[str]:
    """The dependency edges behind several findings, most frequent first.

    81 findings are rarely 81 problems: one facade or one missing allowance
    often explains a dozen of them.
    """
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
    """Modules relaying indirect findings: narrowing one addresses all of its findings."""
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


def _statistics(violations: list[Violation], style: _Style) -> str:
    counts = Counter((v.code, v.rule, v.severity) for v in violations)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0]))
    width = len(str(ordered[0][1]))
    name_width = max(len(rule) for (_, rule, _), _ in ordered)
    return "\n".join(
        f"{count:>{width}}  {style(rule.ljust(name_width), _BOLD)}  "
        + style(f"[{severity.value}]", _COLORS[severity])
        for (_, rule, severity), count in ordered
    )


def _shared_repairs(violations: list[Violation]) -> dict[_Repair, int]:
    """Repair advice repeated verbatim by several findings of one rule."""
    counts = Counter(_Repair(v.code, v.hint) for v in violations if v.hint)
    return {key: count for key, count in counts.items() if count > 1}


def _shared_repair_lines(shared: Mapping[_Repair, int], style: _Style) -> list[str]:
    lines = ["Repairs shared by several findings (shown once):"]
    for (code, hint), count in sorted(shared.items()):
        label, text = f"{code} ({count}x): ", " ".join(hint.split())
        lines.append(f"  {label}{text}" if style.concise else _wrap(label, text))
    return lines


def _render_violation(
    violation: Violation,
    read_line: LineReader,
    style: _Style,
    *,
    show_hint: bool = True,
) -> str:
    location = violation.path or "<project>"
    if violation.line:
        location += f":{violation.line}"
        if violation.column:
            location += f":{violation.column}"
    shown_hint = violation.hint if show_hint else None
    marker = _fix_marker(violation)
    if style.concise:
        if violation.line and not violation.column:
            location += ":1"
        hint = f" -> {' '.join(shown_hint.split())}" if shown_hint else ""
        message = " ".join(violation.message.split())
        tag = f" {marker}" if marker else ""
        return f"{location} {violation.rule}{tag} {message}{hint}"
    severity = style(f"[{violation.severity.value}]", _COLORS[violation.severity])
    header = f"{style(location, _BOLD)}  {style(violation.rule, _BOLD)}  {severity}"
    if marker:
        header += f" {style(marker, _GREEN)}"
    out = [header, f"  {violation.message}"]
    out.extend(_snippet(violation, read_line, style))
    out.extend(_chain(violation))
    if violation.expected:
        out.extend(_expected(violation, violation.expected))
    if shown_hint:
        out.append(_wrap("Hint: ", shown_hint))
    return "\n".join(out)


def _fix_marker(violation: Violation) -> str:
    """`--fix` applies a safe fix, `--fix --unsafe-fixes` an unsafe one.

    A suggestion is never applied; `--diff --suggestions` shows it.
    """
    match violation.fix.applicability if violation.fix else None:
        case Applicability.SAFE:
            return "[fix]"
        case Applicability.UNSAFE:
            return "[unsafe fix]"
        case Applicability.DISPLAY:
            return "[suggestion]"
        case _:
            return ""


def _chain(violation: Violation) -> list[str]:
    links = violation.import_chain
    if not links:
        return []
    connected = all(a.imported == b.importer for a, b in itertools.pairwise(links))
    if connected:
        modules = [links[0].importer, *(link.imported for link in links)]
        return [_wrap("Chain: ", " → ".join(modules))]
    lines = ["  Imports:"]
    for link in links:
        where = f" (line {link.line})" if link.line else ""
        lines.append(f"    {link.importer} → {link.imported}{where}")
    return lines


def _snippet(violation: Violation, read_line: LineReader, style: _Style) -> list[str]:
    if not violation.path or not violation.line:
        return []
    raw = read_line(violation.path, violation.line)
    if not raw.strip():
        return []
    stripped = raw.lstrip()
    indent = len(raw) - len(stripped)
    lines = [f"    {stripped.rstrip()}"]
    if (
        violation.column
        and violation.end_column
        and violation.end_line in (None, violation.line)
    ):
        start = max(violation.column - 1 - indent, 0)
        width = max(violation.end_column - violation.column, 1)
        carets = style("^" * width, _COLORS[violation.severity])
        lines.append("    " + " " * start + carets)
    return lines


def _expected(violation: Violation, expected: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    for key, value in expected.items():
        if (value is None or value in ([], (), {})) and key != "may_depend_on":
            continue
        if key == "may_depend_on" and violation.layer:
            targets = ", ".join(value) if value else "(nothing)"
            lines.append(f"  Allowed: {violation.layer} → {targets}")
        elif machine_only(key, expected) or (
            key == "fix_reason" and violation.hint and str(value) in violation.hint
        ):
            continue
        elif key == "candidates":
            lines.extend(_candidate_lines(value))
        elif key in ("path", "expected_path"):
            lines.append(f"  Expected: {value}")
        else:
            label = key.replace("_", " ").capitalize()
            lines.append(_wrap(f"{label}: ", format_value(value)))
    return lines


def _candidate_lines(candidates: list[Mapping[str, Any]]) -> list[str]:
    """``application/commands/ (ChannelCommands, HelpCommand via ...application)``."""
    lines = ["  Candidates:"]
    for candidate in candidates:
        names = ", ".join(candidate.get("imports", ()))
        via = ", ".join(candidate.get("via", ()))
        detail = f"{names} via {via}" if via else names
        lines.append(
            f"    {candidate['source']} ({detail}) → {candidate['test_path']}"
            if detail
            else f"    {candidate['source']} → {candidate['test_path']}"
        )
    return lines


def _wrap(label: str, text: str) -> str:
    return textwrap.fill(
        text,
        width=_WIDTH,
        initial_indent=f"  {label}",
        subsequent_indent=" " * (len(label) + 2),
        break_on_hyphens=False,
        break_long_words=False,
    )


def _summary(report: Report, style: _Style, *, show_hints: bool) -> str:
    errors = report.count(Severity.ERROR)
    warnings = report.count(Severity.WARNING)
    hints = report.count(Severity.HINT)
    hint_text = _plural(hints, "hint")
    # Configuration hints are always listed; only finding hints are hidden.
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
    tail.append(_plural(report.modules, "module") + scope)
    tail.extend(fixable_summary(report.violations))

    if errors == 0 and warnings == 0:
        checks = " ".join(style(f"✓ {c.value}", _GREEN) for c in report.categories)
        parts = [checks or style("✓ nothing to check", _GREEN)]
        if hints:
            parts.append(hint_text)
        return " · ".join([*parts, *tail])
    mark = style("✗", _RED) if report.failed else style("!", _YELLOW)
    # `5 errors (1 direct)` when some of them are indirect import findings.
    indirect = Counter(v.severity for v in report.violations if is_transitive(v))
    counts: list[str] = []
    for severity, total, word in (
        (Severity.ERROR, errors, "error"),
        (Severity.WARNING, warnings, "warning"),
    ):
        count = _plural(total, word)
        if indirect[severity]:
            count += f" ({total - indirect[severity]} direct)"
        counts.append(count)
    return f"{mark} " + " · ".join([*counts, hint_text, *tail])


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"
