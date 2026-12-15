"""What `smelt debt` changed in a baseline, as the command reports it."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from smelt.diagnostics.debt import DebtEntry
    from smelt.diagnostics.violation import Violation


def render_debt_changes(new: list[Violation], resolved: list[DebtEntry]) -> list[str]:
    """The findings a replaced baseline adds (+) and the entries it drops (-).

    Each line names a rule and a path; a count follows when there are several.
    """
    if not new and not resolved:
        return ["  No new or resolved entries."]
    added = Counter(_Place(v.rule, v.path or _PROJECT) for v in new)
    removed = Counter(_Place(entry.code, entry.path or _PROJECT) for entry in resolved)
    return [
        *(_change("+", place, count) for place, count in sorted(added.items())),
        *(_change("-", place, count) for place, count in sorted(removed.items())),
    ]


def render_rule_counts(findings: list[Violation]) -> list[str]:
    """How many findings of each rule a first baseline records."""
    counts = Counter(v.rule for v in findings)
    return [f"  {count} {rule}" for rule, count in sorted(counts.items())]


# Where a finding without a file location is listed.
_PROJECT = "<project>"


class _Place(NamedTuple):
    rule: str
    path: str


def _change(mark: str, place: _Place, count: int) -> str:
    suffix = f" ({count})" if count > 1 else ""
    return f"  {mark} {place.rule} {place.path}{suffix}"
