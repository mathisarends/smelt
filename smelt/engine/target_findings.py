from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from smelt.diagnostics.violation import Severity

from .targets import TargetKind

if TYPE_CHECKING:
    from pydantic import JsonValue

    from smelt.analysis.context import AnalysisContext
    from smelt.diagnostics.report import Report

    from .targets import Target


@dataclass(frozen=True, slots=True)
class TargetFindings:
    errors: int = 0
    warnings: int = 0
    hints: int = 0
    codes: tuple[str, ...] = ()
    analysis_error: str | None = None

    def to_json(self) -> dict[str, JsonValue] | None:
        if self.analysis_error:
            return None
        return {
            "errors": self.errors,
            "warnings": self.warnings,
            "hints": self.hints,
            "rules": list(self.codes),
        }


def target_findings(
    ctx: AnalysisContext,
    target: Target,
    report: Report | None,
    *,
    analysis_error: str | None,
) -> TargetFindings:
    scoped = (
        [v for v in report.violations if _is_inside(ctx, v.path, target)]
        if report
        else []
    )
    counts = Counter(violation.severity for violation in scoped)
    codes = {violation.code for violation in scoped}
    return TargetFindings(
        errors=counts[Severity.ERROR],
        warnings=counts[Severity.WARNING],
        hints=counts[Severity.HINT],
        codes=tuple(sorted(codes)),
        analysis_error=analysis_error,
    )


def _is_inside(ctx: AnalysisContext, path: str | None, target: Target) -> bool:
    if path is None:
        return False
    if target.kind is TargetKind.PROJECT:
        return True
    if target.path is not None:
        return path == target.path or path.startswith(f"{target.path}/")
    if target.feature is None:
        return False
    package = ctx.files.packages.get(ctx.model.feature_package_for(target.feature))
    return package is not None and path.startswith(f"{package.path}/")
