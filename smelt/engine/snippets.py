from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.files import FileIndex

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from smelt.analysis.context import AnalysisContext
    from smelt.diagnostics.report import LineReader
    from smelt.diagnostics.violation import Violation


def snippet_reader(ctx: AnalysisContext) -> Callable[[Violation], str]:
    read_line = line_reader(ctx)

    def snippet(violation: Violation) -> str:
        if not violation.path or not violation.line:
            return ""
        return read_line(violation.path, violation.line)

    return snippet


def line_reader(ctx: AnalysisContext) -> LineReader:
    files = ctx.__dict__.get("files") or FileIndex(
        ctx.root, ctx.config, store=ctx.store
    )

    def read_line(path: str, line: int) -> str:
        try:
            return str(files.line(path, line))
        except OSError:
            return ""

    return read_line


def read_quoted_sources(ctx: AnalysisContext, violations: Iterable[Violation]) -> None:
    ctx.store.prefetch(
        ctx.root / violation.path
        for violation in violations
        if violation.path and violation.line
    )
