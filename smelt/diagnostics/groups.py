from __future__ import annotations

import json
import posixpath
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, NamedTuple

from .group_records import FindingGroup, GroupKind
from .violation import IMPORT_CYCLE

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from .violation import Violation


_TEST_LOCATION = "tests/misplaced-test"
_WAIT_KINDS = frozenset({"unbounded-wait", "polling-loop"})


def group_findings(violations: Sequence[Violation]) -> list[FindingGroup]:
    groups = [
        *_groups("facade", violations, _facade, minimum=1),
        *_groups("edge", violations, _edge, minimum=2),
        *_groups("cycle", violations, _cycle, minimum=1),
        *_groups("test_move", violations, _test_move, minimum=2),
        *_groups("ordering", violations, _ordering, minimum=2),
        *_groups("shared_helper", violations, _shared_helper, minimum=2),
        *_cause_groups(violations),
    ]
    return sorted(groups, key=lambda group: (-group.count, group.kind, group.key))


def collapse_indirect(
    violations: list[Violation], *, verbose: bool
) -> tuple[list[Violation], dict[str, int]]:
    causes = [None] * len(violations) if verbose else _indirect_causes(violations)
    caused = Counter(
        violations[cause].finding_id for cause in causes if cause is not None
    )
    listed = [
        violation
        for violation, cause in zip(violations, causes, strict=True)
        if cause is None
    ]
    return sorted(listed, key=lambda violation: violation.is_transitive), dict(caused)


class _Import(NamedTuple):
    code: str
    importer: str
    imported: str


def _groups(
    kind: GroupKind,
    violations: Sequence[Violation],
    key: Callable[[Violation], str | None],
    *,
    minimum: int,
) -> list[FindingGroup]:
    members: dict[str, list[Violation]] = defaultdict(list)
    for violation in violations:
        value = key(violation)
        if value is not None:
            members[value].append(violation)
    return [
        FindingGroup.of(kind, value, found)
        for value, found in members.items()
        if len(found) >= minimum
    ]


def _cause_groups(violations: Sequence[Violation]) -> list[FindingGroup]:
    caused: dict[int, list[Violation]] = defaultdict(list)
    for violation, position in zip(
        violations, _indirect_causes(violations), strict=True
    ):
        if position is not None:
            caused[position].append(violation)
    groups: list[FindingGroup] = []
    for position, found in caused.items():
        cause = violations[position]
        reported = _direct_import(cause) or _Import(cause.code, "", "")
        key = f"{cause.code} {reported.importer} -> {reported.imported}"
        groups.append(FindingGroup.of("cause", key, [cause, *found]))
    return groups


def _indirect_causes(violations: Sequence[Violation]) -> list[int | None]:
    direct: dict[_Import, int] = {}
    for position, violation in enumerate(violations):
        reported = _direct_import(violation)
        if reported is not None:
            direct.setdefault(reported, position)
    causes: list[int | None] = []
    for violation in violations:
        links = violation.import_chain if violation.is_transitive else ()
        keys = (_Import(violation.code, link.importer, link.imported) for link in links)
        causes.append(next((direct[key] for key in keys if key in direct), None))
    return causes


def _facade(violation: Violation) -> str | None:
    if not violation.is_transitive:
        return None
    return violation.import_chain[0].imported


def _direct_import(violation: Violation) -> _Import | None:
    if violation.code == IMPORT_CYCLE or violation.is_transitive:
        return None
    if violation.import_chain:
        link = violation.import_chain[0]
        return _Import(violation.code, link.importer, link.imported)
    if violation.source_module and violation.target_module:
        return _Import(violation.code, violation.source_module, violation.target_module)
    return None


def _edge(violation: Violation) -> str | None:
    if violation.code == IMPORT_CYCLE or not violation.edge:
        return None
    return f"{violation.code} {violation.edge}"


def _cycle(violation: Violation) -> str | None:
    return violation.edge if violation.code == IMPORT_CYCLE and violation.edge else None


def _test_move(violation: Violation) -> str | None:
    if violation.code != _TEST_LOCATION or not violation.path:
        return None
    target = (violation.expected or {}).get("path")
    if not isinstance(target, str):
        return None
    return f"{posixpath.dirname(violation.path)}/ -> {posixpath.dirname(target)}/"


def _ordering(violation: Violation) -> str | None:
    if (
        violation.code == "layout/definition-order"
        and (violation.expected or {}).get("scope") == "module"
        and violation.message
        in {
            "imports appear after later definition groups",
            "future-imports appear after later definition groups",
        }
    ):
        return f"{violation.path}: {violation.message}"
    return None


def _shared_helper(violation: Violation) -> str | None:
    expected = violation.expected or {}
    kind = expected.get("kind")
    if violation.code != "tests/unbounded-wait" or kind not in _WAIT_KINDS:
        return None
    helper = expected.get("helper")
    location = expected.get("operation_location")
    if not isinstance(helper, dict) or not isinstance(location, dict):
        return None
    return json.dumps(
        [
            violation.path,
            location,
            helper.get("name"),
            helper.get("definition_line"),
            expected.get("operation"),
            expected.get("kind"),
            expected.get("provenance"),
            violation.severity.value,
            violation.hint,
        ],
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
