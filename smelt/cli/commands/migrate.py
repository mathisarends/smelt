from __future__ import annotations

import difflib
from typing import TYPE_CHECKING

from smelt.cli.file_replacement import replace_file
from smelt.cli.support import EXIT_OK, CliError
from smelt.config import discover_config
from smelt.config.locations import config_files
from smelt.engine.config_migration import migrated_config, review_migration
from smelt.engine.migrated_files import shown_path

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping
    from pathlib import Path

    from smelt.cli.support import Console
    from smelt.engine.migrated_files import MigratedFile


def config_migrate(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    path = (cwd / args.config).resolve() if args.config else discover_config(cwd)
    if path is None:
        raise CliError(
            "no smelt.yml found in this directory or its parents", kind="config"
        )
    files = migrated_config(path)
    return _finish(path, files, console=console, write=args.write)


def _finish(
    path: Path,
    files: Mapping[Path, MigratedFile],
    *,
    console: Console,
    write: bool,
) -> int:
    layer_changes = review_migration(path, files)
    changed = [file for file in files.values() if file.changed]
    if not changed:
        console.print("Configuration already uses the current keys and selectors.")
    elif write:
        for file in changed:
            replace_file(file.path, file.original, file.content)
    _show_changes(path, files, console=console)
    for change in layer_changes:
        console.print(change)
    return EXIT_OK


def _show_changes(
    path: Path,
    files: Mapping[Path, MigratedFile],
    *,
    console: Console,
) -> None:
    base = config_files(path).project[-1].parent
    for file in files.values():
        label = shown_path(file.path, base)
        for note in file.notes:
            console.print(f"{label}: {note}" if len(files) > 1 else note)
        if file.changed:
            console.print(
                "".join(
                    difflib.unified_diff(
                        file.before.splitlines(keepends=True),
                        file.after.splitlines(keepends=True),
                        fromfile=label,
                        tofile=label,
                    )
                ),
                end="",
            )
