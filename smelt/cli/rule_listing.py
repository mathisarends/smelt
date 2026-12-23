from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from smelt.diagnostics.violation import Category
from smelt.rules.base import Integration

if TYPE_CHECKING:
    from smelt.diagnostics.report import RuleMeta
    from smelt.engine.rules.settings import RuleSettings, RuleStatus

    from .support import Console

_FAMILIES = {
    Category.ARCHITECTURE: "Layer boundaries, imports and cycles",
    Category.API: "Package exports and public entry points",
    Category.LAYOUT: "File names, imports and definition order",
    Category.VISIBILITY: "Private names and their callers",
    Category.MODELING: "Domain types, records, enums and exceptions",
    Category.TYPING: "Annotations and type contracts",
    Category.COMPLEXITY: "Control flow, signatures and duplication",
    Category.IDIOMS: "Redundant or ambiguous expressions",
    Category.DISHKA: "Dependency providers",
    Category.FASTAPI: "Route contracts and routers",
    Category.FASTAPI_CANON: "Router and contract separation",
    Category.PYDANTIC: "Models, settings and secrets",
    Category.TESTS: "Test layout, isolation and assertions",
    Category.DOCS: "Document and instruction budgets",
    Category.META: "Policy gaps, suppressions and debt",
    Category.PROJECT: "Project conventions declared in extensions",
}
_STATUS_LEGEND = (
    ("on", "  on: runs project-wide at the shown severity"),
    (
        "scoped",
        "  scoped: runs only where a style override or workspace member enables it",
    ),
    ("off", "  off: not enabled; add it under rules: (catalog severity shown)"),
    (
        "needs policy",
        "  needs policy: declare the policy it needs first; `smelt explain CODE` names it",
    ),
)


def print_listing(
    console: Console,
    metas: list[RuleMeta],
    statuses: dict[str, RuleStatus],
    *,
    integrations: bool,
    source: str | None,
) -> None:
    width = max((len(meta.name) for meta in metas), default=0)
    console.print(f"  {'rule':<{width}} {'status':<12} severity")
    groups = (
        [item.value for item in Integration]
        if integrations
        else [family.value for family in Category]
    )
    for group in groups:
        members = [
            meta
            for meta in metas
            if (meta.integration if integrations else meta.category) == group
        ]
        if not members:
            continue
        console.print(f"{group}:")
        for meta in members:
            status = statuses[meta.code]
            severity = status.severity or meta.default_severity.value
            console.print(f"  {meta.name:<{width}} {status.state:<12} {severity}")
    states = {status.state for status in statuses.values()}
    scope = f"in {source}" if source else "without a smelt.yml"
    legend = [text for state, text in _STATUS_LEGEND if state in states]
    if legend:
        console.print(f"\nstatus {scope}:\n" + "\n".join(legend))


def print_families(
    console: Console,
    statuses: dict[str, RuleStatus],
    settings: RuleSettings | None,
    *,
    families: set[Category],
) -> None:
    for family in Category:
        if family not in families:
            continue
        console.print(f"{family.value:<14} {_FAMILIES[family]}")
    counts = Counter(status.state for status in statuses.values())
    source = settings.source if settings else "catalog defaults"
    console.print(
        f"\n{source} · {len(statuses)} rules · {counts['on']} active · "
        f"{counts['scoped']} scoped · {counts['off']} off · {counts['needs policy']} need policy"
    )
    console.print(
        "smelt explain FAMILY · smelt rules --integrations · smelt rules --all"
    )


def print_queue(
    console: Console, metas: list[RuleMeta], findings: dict[str, int]
) -> None:
    ready = sorted(
        (meta for meta in metas if meta.code in findings),
        key=lambda meta: (findings[meta.code], meta.code),
    )
    width = max((len(meta.name) for meta in ready), default=0)
    console.print(f"  {'findings':>8}  {'rule':<{width}} severity")
    for meta in ready:
        console.print(
            f"  {findings[meta.code]:>8}  {meta.name:<{width}} "
            f"{meta.default_severity.value}"
        )
    waiting = [meta for meta in metas if meta.code not in findings]
    if waiting:
        console.print(
            "\nneeds policy (declare the policy it needs first; "
            "`smelt explain CODE` names it): "
            + ", ".join(meta.name for meta in waiting)
        )
    clean = sum(findings[meta.code] == 0 for meta in ready)
    console.print(
        f"\n{clean} of {len(ready)} rules have no findings and can be enabled as they are. "
        "Review one with `smelt check --select RULE`. "
        "Counts include hints and ignore recorded debt."
    )
