from __future__ import annotations

import posixpath
from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from smelt.diagnostics.violation import Severity, Violation


_COVERAGE_MESSAGES = {
    "architecture/uncovered-source": "source files have incomplete policy coverage",
    "architecture/unclassified-module": "modules have no architecture classification",
}


class _CoverageGroup(NamedTuple):
    code: str
    severity: Severity
    hint: str | None


def condense_coverage(violations: list[Violation]) -> list[Violation]:
    groups: dict[_CoverageGroup, list[Violation]] = {}
    for violation in violations:
        if violation.code in _COVERAGE_MESSAGES and violation.path:
            groups.setdefault(_coverage_group(violation), []).append(violation)
    result: list[Violation] = []
    for violation in violations:
        group = groups.get(_coverage_group(violation), [])
        if len(group) <= 1 or not violation.path:
            result.append(violation)
        elif violation is group[0]:
            paths = [member.path for member in group if member.path]
            message = f"{len(group)} {_COVERAGE_MESSAGES[violation.code]}"
            grouped = replace(
                violation,
                path=posixpath.commonpath(paths),
                message=f"{message}; --format json lists individual paths",
            )
            result.append(grouped)
    return result


def condense_import_order(violations: list[Violation]) -> list[Violation]:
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


def _coverage_group(violation: Violation) -> _CoverageGroup:
    return _CoverageGroup(violation.code, violation.severity, violation.hint)
