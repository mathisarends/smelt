from __future__ import annotations

import ast
import difflib
from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from itertools import chain, product
from typing import TYPE_CHECKING, NamedTuple

from smelt.analysis.errors import AnalysisError
from smelt.diagnostics.fixes import Applicability, FixReport, SkippedFix

from .source_fixes import SourceEdit

if TYPE_CHECKING:
    from collections.abc import Callable

    from smelt.diagnostics.fixes import Fix, TextEdit
    from smelt.diagnostics.violation import Violation

    from .check import CheckOutcome

_ROUNDS = 5
_OVERLAP = "overlaps another fix in the same run; run --fix again"
_UNSAFE = "behavior-changing fix requires --unsafe-fixes"


def apply_fixes(
    outcome: CheckOutcome,
    recheck: Callable[[], CheckOutcome],
    *,
    unsafe: bool = False,
) -> tuple[CheckOutcome, FixReport]:
    applied = 0
    files: dict[str, None] = {}
    skipped: list[SkippedFix] = []
    deferred: list[SkippedFix] = []
    failed: list[SkippedFix] = []
    limited = False
    for _ in range(_ROUNDS):
        plans = _plan(outcome, unsafe=unsafe)
        skipped = list(chain.from_iterable(plan.skipped for plan in plans))
        deferred = list(chain.from_iterable(plan.deferred for plan in plans))
        wrote = False
        for plan in plans:
            if plan.edit is None:
                continue
            try:
                plan.edit.write(outcome.context.root)
            except (AnalysisError, OSError) as exc:
                failed.extend(_skip(v, str(exc)) for v in plan.applied)
                continue
            wrote = True
            applied += len(plan.applied)
            files[plan.path] = None
        if wrote:
            outcome = recheck()
        if not (wrote and deferred):
            break
    else:
        pending = _plan(outcome, unsafe=unsafe)
        skipped = list(chain.from_iterable(plan.skipped for plan in pending))
        deferred = [
            _skip(item, "fix pass limit reached; run --fix again to continue")
            for item in chain.from_iterable(plan.applied for plan in pending)
        ]
        limited = bool(deferred)
        deferred.extend(chain.from_iterable(plan.deferred for plan in pending))
    return outcome, FixReport(
        applied,
        tuple(files),
        (*skipped, *deferred, *failed),
        pass_limit_reached=limited,
    )


def fix_diff(
    outcome: CheckOutcome, *, unsafe: bool = False, suggestions: bool = False
) -> str:
    chunks: list[str] = []
    for plan in _plan(outcome, unsafe=unsafe, suggestions=suggestions):
        if plan.edit is None:
            continue
        before = _lines(plan.edit.original)
        after = _lines(plan.edit.replacement)
        for line in difflib.unified_diff(
            before, after, fromfile=f"a/{plan.path}", tofile=f"b/{plan.path}"
        ):
            chunks.append(line)
            if not line.endswith("\n"):
                chunks.append("\n\\ No newline at end of file\n")
    return "".join(chunks)


class _FilePlan:
    def __init__(self, path: str) -> None:
        self.path = path
        self.edit: SourceEdit | None = None
        self.applied: list[Violation] = []
        self.skipped: list[SkippedFix] = []
        self.deferred: list[SkippedFix] = []


@dataclass(frozen=True, slots=True)
class _Range:
    start: int
    end: int
    replacement: bytes

    def overlaps(self, other: _Range) -> bool:
        if self.start == self.end == other.start == other.end:
            return True
        return self.start < other.end and other.start < self.end


class _Position(NamedTuple):
    line: int
    column: int


class _StaleEditError(AnalysisError):
    pass


def _plan(
    outcome: CheckOutcome, *, unsafe: bool, suggestions: bool = False
) -> list[_FilePlan]:
    allowed = {Applicability.SAFE} | ({Applicability.UNSAFE} if unsafe else set())
    if suggestions:
        allowed.add(Applicability.DISPLAY)
    by_path: dict[str, list[tuple[Violation, Fix]]] = defaultdict(list)
    plans: dict[str, _FilePlan] = {}
    seen: set[tuple[str, tuple[TextEdit, ...]]] = set()
    for violation in outcome.report.violations:
        fix, path = violation.fix, violation.path
        if fix is None or path is None:
            continue
        if fix.applicability is Applicability.DISPLAY and not suggestions:
            continue
        if fix.applicability not in allowed:
            plans.setdefault(path, _FilePlan(path)).skipped.append(
                _skip(violation, _UNSAFE)
            )
            continue
        if (path, fix.edits) not in seen:
            seen.add((path, fix.edits))
            by_path[path].append((violation, fix))
    for path, fixes in by_path.items():
        plan = plans.setdefault(path, _FilePlan(path))
        try:
            _prepare(outcome, plan, fixes)
        except (AnalysisError, OSError, UnicodeError) as exc:
            plan.edit = None
            plan.skipped.extend(_skip(v, str(exc)) for v, _ in fixes)
            plan.applied.clear()
    return [plans[path] for path in sorted(plans)]


def _prepare(
    outcome: CheckOutcome, plan: _FilePlan, fixes: list[tuple[Violation, Fix]]
) -> None:
    ctx = outcome.context
    data = ctx.files.read_text(plan.path).encode("utf-8")
    starts = [0]
    starts.extend(index + 1 for index, byte in enumerate(data) if byte == ord("\n"))
    accepted: list[_Range] = []
    for violation, fix in sorted(fixes, key=lambda item: _first(item[1])):
        try:
            ranges = [_range(data, starts, edit) for edit in fix.edits]
        except _StaleEditError as exc:
            plan.skipped.append(_skip(violation, str(exc)))
            continue
        if any(new.overlaps(old) for new, old in product(ranges, accepted)):
            plan.deferred.append(_skip(violation, _OVERLAP))
            continue
        accepted.extend(ranges)
        plan.applied.append(violation)
    if accepted:
        plan.edit = SourceEdit.prepare(
            ctx, plan.path, partial(_apply, ranges=tuple(accepted))
        )


def _first(fix: Fix) -> _Position:
    return min(_Position(edit.line, edit.column) for edit in fix.edits)


def _range(data: bytes, starts: list[int], edit: TextEdit) -> _Range:
    start = _offset(data, starts, line=edit.line, column=edit.column)
    end = _offset(data, starts, line=edit.end_line, column=edit.end_column)
    if end < start or data[start:end] != edit.original.encode("utf-8"):
        raise _StaleEditError("source changed since the check; run the check again")
    return _Range(start, end, edit.replacement.encode("utf-8"))


def _offset(data: bytes, starts: list[int], *, line: int, column: int) -> int:
    if not 1 <= line <= len(starts):
        raise _StaleEditError("fix position is outside the source")
    limit = starts[line] if line < len(starts) else len(data)
    offset = starts[line - 1] + column - 1
    if not starts[line - 1] <= offset <= limit:
        raise _StaleEditError("fix position is outside the source")
    return offset


def _apply(text: str, *, ranges: tuple[_Range, ...]) -> str:
    crlf = "\r\n" in text
    normalized = text.replace("\r\n", "\n")
    if "\r" in normalized or (crlf and "\n" in text.replace("\r\n", "")):
        raise AnalysisError("mixed line endings require manual editing")
    data = normalized.encode("utf-8")
    for item in sorted(ranges, key=lambda item: item.start, reverse=True):
        data = data[: item.start] + item.replacement + data[item.end :]
    rewritten = data.decode("utf-8")
    try:
        ast.parse(rewritten)
    except SyntaxError as exc:
        raise AnalysisError(
            f"fixes would produce invalid Python ({exc.msg}); no replacement made"
        ) from exc
    return rewritten.replace("\n", "\r\n") if crlf else rewritten


def _skip(violation: Violation, reason: str) -> SkippedFix:
    return SkippedFix(violation.path, violation.rule, violation.line, reason)


def _lines(data: bytes) -> list[str]:
    return data.decode("utf-8").splitlines(keepends=True)
