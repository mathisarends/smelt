from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.cli.baseline_files import debt_targets
from smelt.cli.debt_update import update_debt
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config.workspace import (
    debt_scope_for_path,
)
from smelt.diagnostics.debt import Debt
from smelt.engine.check import CheckOptions
from smelt.engine.check_run import run_check
from smelt.engine.paths import relative_scope

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.diagnostics.debt import DebtEntry


def debt(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    if not args.show and (args.paths or args.format):
        raise CliError("paths and --format require --show")
    outcome = None if args.show else run_check(loaded, CheckOptions(use_debt=False))
    targets = debt_targets(loaded, readonly=args.show or args.prune, show=args.show)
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
                and _is_shown(entry, loaded.member, paths)
            ]
            selected = Debt(tuple(scoped_entries))
            if args.format == "json" and len(targets) != 1:
                shown[scope.path] = selected.to_json()
            else:
                _show_debt(selected, scope.path, args.format or "text", console=console)
        elif outcome is not None:
            update_debt(args, console, loaded, outcome=outcome, scope=scope)
    if args.show and args.format == "json" and len(targets) != 1:
        console.print(json.dumps({"files": shown}, indent=2))
    return EXIT_OK


def _is_shown(entry: DebtEntry, member: str | None, paths: tuple[str, ...]) -> bool:
    location = entry.path or ""
    if member is not None and not location.startswith(member + "/"):
        return False
    return not paths or any(
        path in (".", entry.path) or location.startswith(path.rstrip("/") + "/")
        for path in paths
    )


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
