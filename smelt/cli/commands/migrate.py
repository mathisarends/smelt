from __future__ import annotations

import difflib
from typing import TYPE_CHECKING

from smelt.cli.file_replacement import replace_file
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError
from smelt.config import ConfigError, ConfigIssue, discover_config
from smelt.config.locations import config_files, raw_config
from smelt.engine.binding_migration import (
    convert_bindings,
    renamed_config,
    review_bindings,
)
from smelt.engine.config_migration import (
    load_for_review,
    migrated_config,
    validate_migration,
)
from smelt.engine.migrated_files import shown_path
from smelt.engine.rules.migration import review_rules

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping
    from pathlib import Path

    from smelt.cli.support import Console
    from smelt.engine.migrated_files import MigratedFile

_REVIEW_VERSION = 2
_LEGACY_VERSIONS = (3, 4)
_CURRENT_VERSION = 5


def config_migrate(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    path = (cwd / args.config).resolve() if args.config else discover_config(cwd)
    if path is None:
        raise CliError(
            "no smelt.yml found in this directory or its parents", kind="config"
        )
    root_path = config_files(path).project[-1]
    version = raw_config(root_path).get("version")
    if args.review_v5:
        if version not in _LEGACY_VERSIONS:
            raise ConfigError(
                [ConfigIssue("version", "--review-v5 requires version 3 or 4")]
            )
        return _review_v5(root_path, console)
    if args.review_v3:
        if version != _REVIEW_VERSION:
            raise ConfigError(
                [ConfigIssue("version", "--review-v3 requires version 2")]
            )
        return _review_v3(path, console)
    if version in (*_LEGACY_VERSIONS, _CURRENT_VERSION):
        files = renamed_config(root_path)
        convert_bindings(root_path, files)
    else:
        if version == _REVIEW_VERSION:
            _require_decided(path)
        files = migrated_config(path, enable_policies=version == 1)
    return _finish(path, files, console=console, write=args.write)


def _require_decided(path: Path) -> None:
    review = review_rules(load_for_review(path))
    if review.decisions:
        issues = [ConfigIssue("migration", decision) for decision in review.decisions]
        raise ConfigError(issues)


def _review_v5(path: Path, console: Console) -> int:
    files = renamed_config(path)
    findings = review_bindings(path, files)
    console.print("Binding rules preview (read-only).")
    _show_changes(path, files, console=console)
    for (rule, target), count in sorted(findings.items()):
        console.print(f"  {count}  {rule}  {target}")
    console.print(f"{findings.total()} findings would start failing the default check.")
    return EXIT_VIOLATIONS if findings else EXIT_OK


def _finish(
    path: Path,
    files: Mapping[Path, MigratedFile],
    *,
    console: Console,
    write: bool,
) -> int:
    _show_changes(path, files, console=console)
    validate_migration(path, files)
    changed = [file for file in files.values() if file.changed]
    if not changed:
        console.print("Configuration already uses the current keys and selectors.")
    elif write:
        for file in changed:
            replace_file(file.path, file.original, file.content)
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


def _review_v3(path: Path, console: Console) -> int:
    review = review_rules(load_for_review(path))
    console.print("v3 rule review (read-only). Stored debt entries are not converted.")
    if review.changes:
        console.print("Renames and effective merged settings:")
        for change in review.changes:
            console.print(f"  {change}")
    if review.decisions:
        console.print("Review before migration:")
        for decision in review.decisions:
            console.print(f"  {decision}")
        return EXIT_VIOLATIONS
    console.print("No conflicting rule settings found.")
    return EXIT_OK
