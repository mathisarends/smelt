"""Merge findings that read as one problem in the text listing."""

from __future__ import annotations

import posixpath
from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from smelt.diagnostics.violation import Severity, Violation


def condense_coverage(violations: list[Violation]) -> list[Violation]:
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
