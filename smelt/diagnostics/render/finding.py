"""Render one finding with its location, snippet, evidence and hint."""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, Any

from smelt.diagnostics.fixes import Applicability
from smelt.diagnostics.render.evidence import format_value, machine_only
from smelt.diagnostics.render.style import BOLD, GREEN, SEVERITY_COLORS, wrap

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.diagnostics.render.style import TextStyle
    from smelt.diagnostics.report import LineReader
    from smelt.diagnostics.violation import Violation


def render_finding(
    violation: Violation,
    read_line: LineReader,
    style: TextStyle,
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
    severity = style(
        f"[{violation.severity.value}]", SEVERITY_COLORS[violation.severity]
    )
    header = f"{style(location, BOLD)}  {style(violation.rule, BOLD)}  {severity}"
    if marker:
        header += f" {style(marker, GREEN)}"
    out = [header, f"  {violation.message}"]
    out.extend(_snippet(violation, read_line, style))
    out.extend(_chain(violation))
    if violation.expected:
        out.extend(_expected(violation, violation.expected))
    if shown_hint:
        out.append(wrap("Hint: ", shown_hint))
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
        return [wrap("Chain: ", " → ".join(modules))]
    lines = ["  Imports:"]
    for link in links:
        where = f" (line {link.line})" if link.line else ""
        lines.append(f"    {link.importer} → {link.imported}{where}")
    return lines


def _snippet(
    violation: Violation, read_line: LineReader, style: TextStyle
) -> list[str]:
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
        carets = style("^" * width, SEVERITY_COLORS[violation.severity])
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
            lines.append(wrap(f"{label}: ", format_value(value)))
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
