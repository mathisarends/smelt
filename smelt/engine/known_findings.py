from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from smelt.config.workspace import debt_scope_for_path, debt_scopes
from smelt.diagnostics.debt import Debt
from smelt.rules.meta import ResolvedDebt

from .snippets import read_quoted_sources, snippet_reader

if TYPE_CHECKING:
    from collections.abc import Sequence

    from smelt.analysis.context import AnalysisContext
    from smelt.diagnostics.debt import DebtEntry
    from smelt.diagnostics.violation import Severity, Violation
    from smelt.rules.base import RuleContract

    from .check import CheckOptions
    from .rules.settings import RuleSettings


@dataclass(frozen=True, slots=True)
class DebtComparison:
    violations: tuple[Violation, ...]
    in_debt: int
    resolved: tuple[DebtEntry, ...]


def compare_with_debt(
    ctx: AnalysisContext,
    settings: RuleSettings,
    violations: list[Violation],
    *,
    active: Sequence[tuple[RuleContract, Severity]],
    options: CheckOptions,
) -> DebtComparison:
    in_debt = 0
    resolved: list[DebtEntry] = []
    severity_of = {rule.code: severity for rule, severity in active}
    active_rules = {rule.code: rule for rule, _ in active}
    scopes = debt_scopes(settings.config) if options.use_debt else ()
    if scopes:
        read_quoted_sources(ctx, violations)
    for debt_scope in scopes:
        debt = Debt.load(ctx.root / debt_scope.path, store=ctx.store)
        scoped_entries: list[DebtEntry] = []
        for entry in debt.entries:
            rule = active_rules.get(entry.code)
            if rule is None or debt_scope_for_path(scopes, entry.path) != debt_scope:
                continue
            severity = settings.severity_for_path(
                rule, ctx, entry.path, selected=bool(options.select)
            )
            if severity is not None:
                scoped_entries.append(entry)
        debt = Debt(tuple(scoped_entries))
        violations, known, scope_resolved = debt.match(violations, snippet_reader(ctx))
        resolved.extend(scope_resolved)
        in_debt += len(known)
        if (
            "meta/resolved-debt" in severity_of
            and not options.paths
            and not options.changed
        ):
            violations.extend(
                replace(finding, member=debt_scope.member)
                for finding in _resolved_violations(
                    scope_resolved, debt_scope.path, severity_of["meta/resolved-debt"]
                )
            )
    return DebtComparison(tuple(violations), in_debt, tuple(resolved))


def new_findings(
    ctx: AnalysisContext, baseline: Debt, violations: Sequence[Violation]
) -> list[Violation]:
    read_quoted_sources(ctx, violations)
    return baseline.match(violations, snippet_reader(ctx))[0]


def _resolved_violations(
    resolved: list[DebtEntry], debt_path: str, severity: Severity
) -> list[Violation]:
    rule = ResolvedDebt()
    return [
        rule.violation(
            f"resolved debt entry: {entry.code} {entry.path or ''} ({entry.message})",
            path=debt_path,
            hint="Run `smelt debt --prune` to remove resolved entries.",
        ).with_severity(severity)
        for entry in resolved
    ]
