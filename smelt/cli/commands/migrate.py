from __future__ import annotations

import difflib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from smelt.analysis.context import AnalysisContext
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError
from smelt.config import ConfigError, ConfigIssue, discover_config, load_config
from smelt.config.locations import config_files, raw_config
from smelt.engine.config_migration import (
    load_for_review,
    migrated_config,
    renamed_config,
)
from smelt.engine.migrated_files import shown_path
from smelt.engine.rules.migration import review_rules
from smelt.engine.rules.settings import RuleSettings
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    import argparse

    from smelt.cli.support import Console
    from smelt.engine.migrated_files import MigratedConfig

_REVIEW_VERSION = 2
_SUPPORTED_VERSIONS = (3, 4)


def config_migrate(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    path = (cwd / args.config).resolve() if args.config else discover_config(cwd)
    if path is None:
        raise CliError(
            "no smelt.yml found in this directory or its parents", kind="config"
        )
    root_path = config_files(path).project[-1]
    version = raw_config(root_path).get("version")
    if version in _SUPPORTED_VERSIONS:
        migrated = renamed_config(path)
    elif args.review_v3:
        return _review_v3(path, console)
    else:
        if version == _REVIEW_VERSION:
            _require_decided(path)
        migrated = migrated_config(path, enable_policies=version == 1)
    return _finish(path, migrated, console=console, write=args.write)


def _require_decided(path: Path) -> None:
    review = review_rules(load_for_review(path))
    if review.decisions:
        issues = [ConfigIssue("migration", decision) for decision in review.decisions]
        raise ConfigError(issues)


def _finish(
    path: Path,
    migrated: MigratedConfig,
    *,
    console: Console,
    write: bool,
) -> int:
    files = migrated.files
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
    store = migrated.preview()
    loaded = load_config(path, store=store)
    policy = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
    policy.validate_packages(AnalysisContext(loaded.root, loaded.config, store=store))
    for source in sorted(migrated.bases.outdated):
        console.print(
            f"{source.as_posix()}: this installed base still uses retired names; "
            "upgrade its package before the next check."
        )
    changed = [file for file in files.values() if file.changed]
    if not changed:
        console.print("Configuration already uses the current keys and selectors.")
    elif write:
        for file in changed:
            _replace(file.path, file.original, file.content)
    return EXIT_OK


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


def _replace(path: Path, original: bytes, replacement: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        temporary.write_bytes(replacement)
        temporary.chmod(path.stat().st_mode)
        if path.read_bytes() != original:
            raise CliError(
                "configuration changed while migrating; run the command again",
                kind="config",
            )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
