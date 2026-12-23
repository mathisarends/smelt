from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from smelt.analysis.coverage import CoverageEntry, is_governed

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.model import ModuleInfo

    from .targets import Target


@dataclass(frozen=True, slots=True)
class PlannedPlacement:
    policy_status: Literal["governed", "unclassified"]
    reason: str = "Planned placement; no source has been analyzed at this path yet."

    def to_json(self) -> dict[str, str]:
        return {
            "status": "planned",
            "policy_status": self.policy_status,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class CoverageTotals:
    complete: bool
    files: int

    def to_json(self) -> dict[str, bool | int]:
        return {"complete": self.complete, "files": self.files}


@dataclass(frozen=True, slots=True)
class CoverageBrief:
    strict: bool
    found: PlannedPlacement | CoverageEntry | CoverageTotals

    @property
    def mode(self) -> str:
        return "strict" if self.strict else "configured"

    def summary(self) -> str:
        match self.found:
            case PlannedPlacement(reason=reason):
                return f"{self.mode}; planned. {reason}"
            case CoverageEntry(status=status, reason=reason):
                return f"{self.mode}; {status}. {reason}"
            case CoverageTotals(complete=complete, files=files):
                state = "complete" if complete else "incomplete"
                return (
                    f"{self.mode}; {state} policy assignment for {files} source files."
                )

    def to_json(self) -> dict[str, Any]:
        return {"mode": self.mode, **self.found.to_json()}


def coverage_brief(
    ctx: AnalysisContext, target: Target, *, info: ModuleInfo | None
) -> CoverageBrief:
    strict = ctx.config.strict_coverage
    if target.planned:
        governed = is_governed(info, layers_declared=bool(ctx.model.layers))
        return CoverageBrief(
            strict, PlannedPlacement("governed" if governed else "unclassified")
        )
    if target.path:
        entry = ctx.coverage.for_path(target.path)
        if entry is not None:
            return CoverageBrief(strict, entry)
    entries = [
        entry
        for entry in ctx.coverage.entries
        if target.feature is None or entry.feature == target.feature
    ]
    complete = (
        ctx.coverage.complete
        if target.feature is None
        else all(
            entry.status in ("governed", "facade", "excluded") for entry in entries
        )
    )
    return CoverageBrief(strict, CoverageTotals(complete, len(entries)))
