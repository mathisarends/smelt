from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from smelt.diagnostics.violation import Severity

from .paths import within_any

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.analysis.context import AnalysisContext
    from smelt.diagnostics.debt import DebtEntry
    from smelt.diagnostics.report import Comparison, Report
    from smelt.diagnostics.violation import Violation
    from smelt.rules.base import RuleContract, RuleSet


@dataclass(frozen=True, slots=True)
class CheckOptions:
    paths: tuple[str, ...] = ()
    changed: bool = False
    base: str | None = None
    select: tuple[str, ...] = ()
    ignore: tuple[str, ...] = ()
    fail_on: Severity = Severity.ERROR
    use_debt: bool = True
    strict_coverage: bool = False
    show_coverage: bool = False
    comparison_root: Path | None = None
    staged: bool = False
    repository_root: Path | None = None
    comparison: Comparison | None = None

    def includes(self, path: str | None) -> bool:
        return not self.paths or within_any(path, self.paths)


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    report: Report
    context: AnalysisContext
    rules: RuleSet
    active: tuple[tuple[RuleContract, Severity], ...]
    unfiltered: tuple[Violation, ...] = ()
    resolved_debt: tuple[DebtEntry, ...] = ()
