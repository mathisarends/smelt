from __future__ import annotations

from typing import TYPE_CHECKING

from smelt import __version__
from smelt.cli.settings_report import show_redundant, show_settings
from smelt.cli.style_files import (
    SchemaLine,
    SkillDrift,
    StyleCopy,
    outdated_schemas,
    project_config,
    style_copy,
    style_drift,
)
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError, Console
from smelt.config import load_config
from smelt.rules.packs import legacy_pack_codes

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable
    from pathlib import Path


def style_sync(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    config = project_config(cwd, args.config)
    if args.command == "style" and not config.is_file():
        raise CliError(f"{config} is missing. Run `smelt init` first.")
    if not config.is_file() and not (config.parent / "pyproject.toml").is_file():
        raise CliError(f"{config.parent} has no pyproject.toml")
    console.print(f"Smelt House Style {__version__}")
    copy = style_copy(config.parent)
    if args.action == "sync":
        if args.check:
            return _check_copy(config, console, copy, active=args.active)
        if args.active:
            raise CliError("--active requires --check")
        _sync(config, console, copy, force=args.force)
        if args.command == "policy":
            _refresh_schemas(config, console)
        return EXIT_OK
    if args.action == "check":
        return _check(config, console, copy, active=args.active)
    schemas = outdated_schemas(config)
    _show_files((copy, *schemas), console)
    if not copy.current:
        console.print("Run `smelt style sync` to refresh the House Style.")
    if schemas:
        console.print(
            "Run `smelt config migrate --write` to refresh the schema references."
        )
    show_settings(config, console, copy)
    return EXIT_OK


def _check_copy(
    config: Path, console: Console, copy: StyleCopy, *, active: bool
) -> int:
    _show_files((copy,), console)
    if not copy.current:
        _show_repair(console, copy)
        return EXIT_VIOLATIONS
    if active and not _active(config, console, copy):
        return EXIT_VIOLATIONS
    return EXIT_OK


def _check(config: Path, console: Console, copy: StyleCopy, *, active: bool) -> int:
    drift = style_drift(config, copy)
    if not drift:
        if active and not _active(config, console, copy):
            return EXIT_VIOLATIONS
        if config.is_file() and show_redundant(config.resolve(), console):
            return EXIT_VIOLATIONS
        console.print("  Smelt settings are up to date.")
        return EXIT_OK
    _show_files(drift, console)
    skill = next((file for file in drift if isinstance(file, SkillDrift)), None)
    if skill and skill.status == "missing":
        console.print(
            "Move the incomplete .agents/skills/smelt directory aside "
            "and run `smelt skill install`."
        )
    elif skill:
        console.print(
            "Back up local skill edits before running `smelt skill install --force`."
        )
    if not copy.current:
        _show_repair(console, copy)
    if any(isinstance(file, SchemaLine) for file in drift):
        console.print(
            "Run `smelt config migrate --write` to refresh the schema references."
        )
    return EXIT_VIOLATIONS


def _show_repair(console: Console, copy: StyleCopy) -> None:
    if copy.status == "modified":
        console.print("Sync overwrites edits. Move your own to smelt.yml.")
    if copy.status == "missing":
        console.print("Remove this check if the project does not use the House Style.")
    console.print("Run `smelt style sync` and commit the updated file.")


def _active(config: Path, console: Console, copy: StyleCopy) -> bool:
    if config.is_file() and copy.path in load_config(config).inputs:
        return True
    console.print(
        f"{config.name} does not load {copy.name}. "
        f"Add it to the existing bases or set extends: [{copy.name}]."
    )
    return False


def _show_files(
    files: Iterable[StyleCopy | SchemaLine | SkillDrift], console: Console
) -> None:
    for file in files:
        console.print(f"  {file.name}  {file.status}")


def _sync(config: Path, console: Console, copy: StyleCopy, *, force: bool) -> None:
    if not force and copy.installed is not None and copy.version is None:
        raise CliError(
            f"{copy.name} has no House Style header. "
            "Back up local settings before using `smelt style sync --force`."
        )
    if copy.current:
        console.print(f"  {copy.name}  up to date")
    else:
        _show_pack_migration(copy, console)
        copy.write()
        console.print(f"  Wrote {copy.name}")
    console.print("House Style synchronized.")
    if copy.installed is None:
        console.print(
            f"To adopt the settings, add {copy.name} to extends in {config.name}."
        )
    console.print("Run `smelt style show` to inspect the effective style.")


def _show_pack_migration(copy: StyleCopy, console: Console) -> None:
    if copy.installed is None:
        return
    entries = {line.strip() for line in copy.installed.splitlines()}
    moved = sorted(code for code in legacy_pack_codes() if f"{code}: on" in entries)
    if moved:
        console.print(
            "These checks are now optional. To keep them, add their sources to extensions, run smelt extensions sync and enable the rules in smelt.yml."
        )
        for code in moved:
            console.print(f"  {code}  package:smelt-cli/{code.partition('/')[0]}")


def _refresh_schemas(config: Path, console: Console) -> None:
    for schema in outdated_schemas(config):
        schema.write()
        console.print(f"  Updated the schema line in {schema.name}")
