"""smelt debt: record, prune and show accepted findings."""

from __future__ import annotations

import json
import posixpath
from typing import TYPE_CHECKING

from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config import CONFIG_FILENAME
from smelt.config.workspace import (
    DebtScope,
    debt_scope_for_path,
    debt_scopes,
    member_config_files,
)
from smelt.diagnostics.debt import Debt
from smelt.diagnostics.render.debt import render_debt_changes, render_rule_counts
from smelt.diagnostics.violation import Severity
from smelt.engine.check import CheckOptions, relative_scope, run_check, snippet_reader
from smelt.engine.rule_settings import RuleSettings

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.config import LoadedConfig
    from smelt.engine.check import CheckOutcome


def debt(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    if not args.show and (args.paths or args.format):
        raise CliError("paths and --format require --show")
    outcome = None if args.show else run_check(loaded, CheckOptions(use_debt=False))
    targets = _debt_targets(loaded, readonly=args.show or args.prune, show=args.show)
    if outcome is not None:
        for scope in targets:
            Debt.load(loaded.root / scope.path)
    shown: dict[str, dict[str, object]] = {}
    paths = tuple(relative_scope(loaded.root, cwd, raw) for raw in args.paths)
    for scope in targets:
        if args.show:
            existing = Debt.load(loaded.root / scope.path, store=loaded.source)
            scoped_entries = [
                entry
                for entry in existing.entries
                if debt_scope_for_path(targets, entry.path) == scope
                and (
                    loaded.member is None
                    or (entry.path or "").startswith(loaded.member + "/")
                )
                and (
                    not paths
                    or any(
                        path in (".", entry.path)
                        or (entry.path or "").startswith(path.rstrip("/") + "/")
                        for path in paths
                    )
                )
            ]
            selected = Debt(scoped_entries)
            if args.format == "json" and len(targets) != 1:
                shown[scope.path] = selected.to_json()
            else:
                _show_debt(selected, scope.path, args.format or "text", console=console)
        elif outcome is not None:
            _update_debt(args, console, loaded, outcome=outcome, scope=scope)
    if args.show and args.format == "json" and len(targets) != 1:
        console.print(json.dumps({"files": shown}, indent=2))
    return EXIT_OK


def _update_debt(
    args: argparse.Namespace,
    console: Console,
    loaded: LoadedConfig,
    *,
    outcome: CheckOutcome,
    scope: DebtScope,
) -> None:
    targets = _debt_targets(loaded, readonly=args.prune)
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
    current = [
        v
        for v in outcome.unfiltered
        if v.code != "meta/resolved-debt"
        and v.severity is not Severity.HINT
        and debt_scope_for_path(targets, v.path) == scope
    ]
    existing = Debt.load(path)
    policy = RuleSettings(outcome.rules, loaded)
    active = {
        rule.code: rule
        for rule, _ in outcome.active
        if rule.code != "meta/resolved-debt"
    }
    eligible = [
        entry
        for entry in existing.entries
        if debt_scope_for_path(targets, entry.path) == scope
        and (rule := active.get(entry.code)) is not None
        and policy.severity_for_path(rule, outcome.context, entry.path)
        not in (None, Severity.HINT)
    ]
    dormant = [entry for entry in existing.entries if entry not in eligible]
    if args.prune:
        checked = Debt(eligible)
        _, known, resolved = checked.match(current, snippet)
        # Upgrade legacy import fingerprints without accepting any new debt.
        updated = Debt.from_violations(known, snippet)
        combined = Debt([*updated.entries, *dormant])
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
        # A clean member needs no baseline; one it already has is still emptied.
        if scope.member is not None and not current and not replaced:
            console.print(f"Skipped {scope.member}: no findings to record")
            return
        recorded = Debt(eligible)
        new, _, resolved = recorded.match(current, snippet)
        updated = Debt.from_violations(current, snippet)
        combined = Debt([*updated.entries, *dormant])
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
        file = (
            loaded.path
            if scope.member is None
            else member_config_files(loaded.root).get(
                scope.member, loaded.root / scope.member / CONFIG_FILENAME
            )
        )
        local = (
            relative
            if scope.member is None
            else posixpath.relpath(relative, scope.member)
        )
        _enable_debt(file, local)
        console.print(
            f"Added `debt: {local}` to {file.relative_to(loaded.root).as_posix()}"
        )


def _debt_targets(
    loaded: LoadedConfig, *, readonly: bool, show: bool = False
) -> tuple[DebtScope, ...]:
    if loaded.config.project.workspace != "uv":
        return (DebtScope(loaded.config.debt or _DEFAULT_DEBT),)
    if readonly:
        configured = debt_scopes(loaded.config)
        if loaded.member is not None:
            member_files = tuple(
                scope for scope in configured if scope.member == loaded.member
            )
            if member_files or not show:
                return member_files
            return tuple(scope for scope in configured if scope.member is None) or (
                DebtScope(posixpath.join(loaded.member, _DEFAULT_DEBT), loaded.member),
            )
        return configured
    # Only per-member debt discovery needs the workspace inventory.
    from smelt.analysis.workspace import workspace_members  # noqa: PLC0415

    targets = []
    for member in workspace_members(loaded.root):
        if member.skipped is not None or (
            loaded.member is not None and member.path != loaded.member
        ):
            continue
        policy = loaded.config.members.get(member.path)
        relative = (
            policy.debt
            if policy is not None and policy.debt is not None
            else _DEFAULT_DEBT
        )
        targets.append(DebtScope(posixpath.join(member.path, relative), member.path))
    if loaded.member is None:
        targets.append(DebtScope(loaded.config.debt or _DEFAULT_DEBT))
    return tuple(sorted(targets, key=lambda scope: -len(scope.member or "")))


_DEFAULT_DEBT = ".smelt/debt.json"


def _show_debt(debt: Debt, path: str, output_format: str, *, console: Console) -> None:
    data = debt.to_json()
    if output_format == "json":
        console.print(json.dumps(data, indent=2))
        return
    groups = data["violations"]
    console.print(
        f"Debt baseline: {path} ({len(groups)} group{'s' if len(groups) != 1 else ''}, "
        f"{len(debt.entries)} matching entr{'y' if len(debt.entries) == 1 else 'ies'})"
    )
    for group in groups:
        location = group["path"] or "<project>"
        if group.get("scope"):
            location += f"::{group['scope']}"
        count = len(group["fingerprints"])
        console.print(
            f"{group['rule']} {location} ({count} accepted entr{'y' if count == 1 else 'ies'})"
        )
        if group["message"]:
            console.print(f"  {group['message']}")


def _enable_debt(config: Path, relative: str) -> None:
    """Set the debt key, uncommenting the line `smelt init` leaves if it is there."""
    text = config.read_text(encoding="utf-8") if config.exists() else ""
    line = f"debt: {relative}"
    lines = text.splitlines()
    for index, existing in enumerate(lines):
        if existing.strip() in (f"# {line}", f"#{line}"):
            lines[index] = line
            config.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            return
    separator = "" if not text or text.endswith("\n") else "\n"
    config.write_text(f"{text}{separator}{line}\n", encoding="utf-8", newline="\n")
