from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.config.workspace import debt_scope_for_path
from smelt.diagnostics.debt import Debt
from smelt.diagnostics.render.debt import render_debt_changes, render_rule_counts
from smelt.diagnostics.violation import Severity
from smelt.engine.rules.settings import RuleSettings
from smelt.engine.snippets import snippet_reader

from .baseline_files import debt_targets, enable_debt
from .support import CliError, Console

if TYPE_CHECKING:
    import argparse

    from smelt.config import LoadedConfig
    from smelt.config.workspace import DebtScope
    from smelt.diagnostics.debt import DebtEntry
    from smelt.engine.check import CheckOutcome


def update_debt(
    args: argparse.Namespace,
    console: Console,
    loaded: LoadedConfig,
    *,
    outcome: CheckOutcome,
    scope: DebtScope,
) -> None:
    targets = debt_targets(loaded, readonly=args.prune)
    relative = scope.path
    path = loaded.root / relative
    configured = (
        loaded.config.debt
        if scope.member is None
        else getattr(loaded.config.members.get(scope.member), "debt", None)
    )
    if any(v.code == "architecture/uncovered-source" for v in outcome.unfiltered):
        raise CliError(
            "Resolve strict coverage gaps (architecture/uncovered-source) before "
            "recording or pruning debt; coverage cannot be accepted as debt. "
            "`smelt check --select architecture/uncovered-source` lists them."
        )
    snippet = snippet_reader(outcome.context)
    scoped = [
        violation
        for violation in outcome.unfiltered
        if debt_scope_for_path(targets, violation.path) == scope
    ]
    current = [
        violation
        for violation in scoped
        if violation.code != "meta/resolved-debt"
        and violation.severity is not Severity.HINT
    ]
    existing = Debt.load(path)
    scoped_entries = [
        entry
        for entry in existing.entries
        if debt_scope_for_path(targets, entry.path) == scope
    ]
    eligible = _assessed_entries(scoped_entries, loaded, outcome)
    dormant = [entry for entry in existing.entries if entry not in eligible]
    if args.prune:
        checked = Debt(tuple(eligible))
        _, known, resolved = checked.match(current, snippet)
        updated = Debt.from_violations(known, snippet)
        combined = Debt((*updated.entries, *dormant))
        combined.write(path)
        remaining = len(existing.entries) - len(resolved)
        console.print(
            f"Removed {len(resolved)} resolved entr{'y' if len(resolved) == 1 else 'ies'} "
            f"from {relative} ({remaining} remain)"
        )
        if resolved:
            console.print("\n".join(render_debt_changes([], resolved)))
    else:
        replaced = path.is_file()
        if scope.member is not None and not current and not replaced:
            console.print(f"Skipped {scope.member}: no findings to record")
            return
        recorded = Debt(tuple(eligible))
        new, _, resolved = recorded.match(current, snippet)
        updated = Debt.from_violations(current, snippet)
        combined = Debt((*updated.entries, *dormant))
        combined.write(path)
        console.print(
            f"Wrote {relative} ({len(current)} violation{'s' * (len(current) != 1)}, "
            f"{len(updated.entries)} matching entr{'y' if len(updated.entries) == 1 else 'ies'})"
        )
        changes = (
            render_debt_changes(new, resolved)
            if replaced
            else render_rule_counts(current)
        )
        if changes:
            console.print("\n".join(changes))
    if dormant:
        console.print(
            f"Kept {len(dormant)} unassessed debt entries for inactive or hint-only rules."
        )
    if configured is None:
        local, file = enable_debt(loaded, scope)
        console.print(
            f"Added `debt: {local}` to {file.relative_to(loaded.root).as_posix()}"
        )


def _assessed_entries(
    entries: list[DebtEntry], loaded: LoadedConfig, outcome: CheckOutcome
) -> list[DebtEntry]:
    settings = RuleSettings(outcome.rules, loaded)
    active = {
        rule.code: rule
        for rule, _ in outcome.active
        if rule.code != "meta/resolved-debt"
    }
    assessed: list[DebtEntry] = []
    for entry in entries:
        rule = active.get(entry.code)
        if rule is None:
            continue
        severity = settings.severity_for_path(rule, outcome.context, entry.path)
        if severity not in (None, Severity.HINT):
            assessed.append(entry)
    return assessed
