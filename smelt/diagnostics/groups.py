"""Findings that share one decision or fix, for the JSON ``groups`` summary.

86 findings are rarely 86 problems: one facade re-exporting an adapter, one
missing cross-feature allowance or one old test directory explains many of them.
A group only points at findings; every finding stays in ``violations``.
"""

from __future__ import annotations

import json
import posixpath
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from smelt.diagnostics.violation import Violation


def group_findings(violations: list[Violation]) -> list[dict[str, Any]]:
    """Facades, dependency edges, cycles and test moves behind several findings.

    Edges and test moves need two findings to form a group; a facade or a cycle
    is one decision even behind a single finding. A cause group joins a direct
    import finding with the indirect findings it causes.
    """
    groups = [
        *_groups("facade", violations, _facade, minimum=1),
        *_groups("edge", violations, _edge, minimum=2),
        *_groups("cycle", violations, _cycle, minimum=1),
        *_groups("test_move", violations, _test_move, minimum=2),
        *_groups("ordering", violations, _ordering, minimum=2),
        *_groups("shared_helper", violations, _shared_helper, minimum=2),
        *_cause_groups(violations),
    ]
    return sorted(groups, key=lambda g: (-g["count"], g["kind"], g["key"]))


def collapse_indirect(
    violations: list[Violation], *, verbose: bool
) -> tuple[list[Violation], dict[str, int]]:
    """The findings a report lists, direct ones first, and what each one causes.

    Without `verbose`, an indirect finding caused by a listed direct finding is
    left out and counted on its cause's id; one without a cause stays listed.
    """
    causes = [None] * len(violations) if verbose else _indirect_causes(violations)
    caused = Counter(
        violations[cause].finding_id for cause in causes if cause is not None
    )
    listed = [
        violation
        for violation, cause in zip(violations, causes, strict=True)
        if cause is None
    ]
    return sorted(listed, key=is_transitive), dict(caused)


def is_transitive(violation: Violation) -> bool:
    """An import finding reached through other modules, not the import itself."""
    return violation.code != _CYCLE and len(violation.import_chain) > 1


def finding_usage_scopes(violations: list[Violation]) -> list[dict[str, Any]]:
    scopes: list[dict[str, Any]] = []
    for violation in violations:
        scope = (violation.expected or {}).get("usage_scope")
        if isinstance(scope, dict) and scope not in scopes:
            scopes.append(scope)
    return scopes


_CYCLE = "architecture/import-cycle"
_TEST_LOCATION = "tests/misplaced-test"


class _Import(NamedTuple):
    """An import that a direct finding of the rule `code` reports."""

    code: str
    importer: str
    imported: str


def _groups(
    kind: str,
    violations: list[Violation],
    key: Callable[[Violation], str | None],
    *,
    minimum: int,
) -> list[dict[str, Any]]:
    members: dict[str, list[Violation]] = defaultdict(list)
    for violation in violations:
        value = key(violation)
        if value is not None:
            members[value].append(violation)
    return [
        _group(kind, value, found)
        for value, found in members.items()
        if len(found) >= minimum
    ]


def _cause_groups(violations: list[Violation]) -> list[dict[str, Any]]:
    """Each direct finding with the indirect findings it causes, cause first."""
    caused: dict[int, list[Violation]] = defaultdict(list)
    for violation, position in zip(
        violations, _indirect_causes(violations), strict=True
    ):
        if position is not None:
            caused[position].append(violation)
    groups: list[dict[str, Any]] = []
    for position, found in caused.items():
        cause = violations[position]
        reported = _direct_import(cause) or _Import(cause.code, "", "")
        key = f"{cause.code} {reported.importer} -> {reported.imported}"
        group = _group("cause", key, [cause, *found])
        group["cause"] = cause.finding_id
        groups.append(group)
    return groups


def _indirect_causes(violations: Sequence[Violation]) -> list[int | None]:
    """For each finding, the position of the direct finding that causes it.

    An indirect finding is caused by a direct finding of its rule whose import
    lies on its import chain: fixing that import breaks the chain. The first
    such import along the chain is the cause. A finding without one has none.
    """
    direct: dict[_Import, int] = {}
    for position, violation in enumerate(violations):
        reported = _direct_import(violation)
        if reported is not None:
            direct.setdefault(reported, position)
    causes: list[int | None] = []
    for violation in violations:
        links = violation.import_chain if is_transitive(violation) else ()
        keys = (_Import(violation.code, link.importer, link.imported) for link in links)
        causes.append(next((direct[key] for key in keys if key in direct), None))
    return causes


def _group(kind: str, key: str, found: list[Violation]) -> dict[str, Any]:
    codes = {v.code for v in found}
    group: dict[str, Any] = {
        "kind": kind,
        "key": key,
        "count": len(found),
        "rules": sorted(codes),
        "violations": [v.finding_id for v in found],
    }
    if kind in ("facade", "edge", "cause"):
        transitive = sum(is_transitive(v) for v in found)
        group["direct"] = len(found) - transitive
        group["transitive"] = transitive
    if kind == "facade":
        edges = {v.edge for v in found if v.edge}
        group["edges"] = sorted(edges)
    if kind == "cycle":
        first = found[0]
        group["witness"] = [link.to_json() for link in first.import_chain]
        group["type_checking_only"] = bool(
            first.expected and first.expected.get("type_checking_only")
        )
    if kind == "shared_helper":
        expected = found[0].expected or {}
        affected_tests = [
            {
                "test": (v.expected or {})["test"],
                "call_line": (v.expected or {})["helper"]["call_line"],
                "call_lines": (v.expected or {})["helper"]["call_lines"],
                "violation": v.finding_id,
            }
            for v in found
        ]
        group.update(
            operation=expected["operation"],
            location={"path": found[0].path, **expected["operation_location"]},
            helper={
                "name": expected["helper"]["name"],
                "definition_line": expected["helper"]["definition_line"],
            },
            repair=found[0].hint,
            affected_tests=sorted(
                affected_tests,
                key=lambda test: (
                    test["call_line"] or 0,
                    test["test"],
                    test["violation"],
                ),
            ),
        )
        group["violations"] = sorted(group["violations"])
    return group


def _facade(violation: Violation) -> str | None:
    """The module relaying a transitive import: narrowing it fixes the chain."""
    if not is_transitive(violation):
        return None
    return violation.import_chain[0].imported


def _direct_import(violation: Violation) -> _Import | None:
    """The import a direct import finding reports."""
    if violation.code == _CYCLE or is_transitive(violation):
        return None
    if violation.import_chain:
        link = violation.import_chain[0]
        return _Import(violation.code, link.importer, link.imported)
    if violation.source_module and violation.target_module:
        return _Import(violation.code, violation.source_module, violation.target_module)
    return None


def _edge(violation: Violation) -> str | None:
    if violation.code == _CYCLE or not violation.edge:
        return None
    return f"{violation.code} {violation.edge}"


def _cycle(violation: Violation) -> str | None:
    return violation.edge if violation.code == _CYCLE and violation.edge else None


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
    helper = expected.get("helper")
    location = expected.get("operation_location")
    if (
        violation.code != "tests/unbounded-wait"
        or expected.get("kind") != "unbounded-wait"
        or not isinstance(helper, dict)
        or not isinstance(location, dict)
    ):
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
