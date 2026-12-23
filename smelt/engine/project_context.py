from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.context import AnalysisContext
from smelt.analysis.coverage import CoverageIndex
from smelt.analysis.files import FileIndex

from .native_core import NativeRun, analyze

if TYPE_CHECKING:
    from smelt.config import LoadedConfig

    from .native_core import NativeAnalysis


def project_context(
    loaded: LoadedConfig, *, document_targets: tuple[str, ...] = ()
) -> AnalysisContext:
    run = NativeRun(
        select=(),
        ignore=(),
        strict_coverage=False,
        configuration_findings=False,
        rules=False,
        document_targets=document_targets,
    )
    ctx = AnalysisContext(loaded.root, loaded.config, store=loaded.source)
    attach_analysis(ctx, analyze(loaded, run))
    return ctx


def attach_analysis(ctx: AnalysisContext, result: NativeAnalysis) -> None:
    if "files" not in ctx.__dict__:
        ctx.files = FileIndex.from_inventory(
            ctx.root, ctx.config, result.files, store=ctx.store
        )
    if "coverage" not in ctx.__dict__:
        ctx.coverage = CoverageIndex.from_report(result.analysis.coverage.to_json())
