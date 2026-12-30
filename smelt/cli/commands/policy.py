from __future__ import annotations

from typing import TYPE_CHECKING

from smelt import __version__
from smelt.cli.policy_files import (
    PolicyCopy,
    SchemaLine,
    SkillDrift,
    outdated_schemas,
    policy_copy,
    policy_drift,
    project_config,
)
from smelt.cli.settings_report import show_redundant, show_settings
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError, Console
from smelt.config import load_config
from smelt.rules.packs import legacy_pack_rules

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable
    from pathlib import Path


def policy(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    config = project_config(cwd, args.config)
    if not (config.parent / "pyproject.toml").is_file():
        raise CliError(f"{config.parent} has no pyproject.toml")
    console.print(f"Smelt Policy {__version__}")
    copy = policy_copy(config.parent)
    if args.action == "sync":
        _sync(config, console, copy, force=args.force)
        return EXIT_OK
    if args.action == "check":
        return _check(config, console, copy, active=args.active)
    schemas = outdated_schemas(config)
    _show_files((copy, *schemas), console)
    if schemas or not copy.current:
        console.print("Run `smelt policy sync` to refresh these files.")
    show_settings(config, console, copy)
    return EXIT_OK


def _check(config: Path, console: Console, copy: PolicyCopy, *, active: bool) -> int:
    drift = policy_drift(config, copy)
    if not drift:
        if active and copy.path not in load_config(config).inputs:
            console.print(
                f"{config.name} does not load {copy.name}. "
                f"Add it to the existing bases or set extends: [{copy.name}]."
            )
            return EXIT_VIOLATIONS
        if config.is_file() and show_redundant(config.resolve(), console):
            return EXIT_VIOLATIONS
        console.print("  Smelt settings are up to date.")
        return EXIT_OK
    _show_files(drift, console)
    if copy.status == "modified":
        console.print("Sync overwrites edits. Move your own to smelt.yml.")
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
    if any(not isinstance(file, SkillDrift) for file in drift):
        console.print("Run `smelt policy sync` and commit the updated files.")
    return EXIT_VIOLATIONS


def _show_files(
    files: Iterable[PolicyCopy | SchemaLine | SkillDrift], console: Console
) -> None:
    for file in files:
        console.print(f"  {file.name}  {file.status}")


def _sync(config: Path, console: Console, copy: PolicyCopy, *, force: bool) -> None:
    if not force and copy.installed is not None and copy.version is None:
        if copy.name == "smelt.base.yml" and copy.installed.startswith(
            "# House Policy "
        ):
            raise CliError(
                "Move the old House Policy file smelt.base.yml aside. "
                "Extend .smelt/base.yml, then run `smelt policy sync` "
                "before upgrading a legacy config with Smelt 0.40.0."
            )
        raise CliError(
            f"{copy.name} has no policy header. "
            "Back up local settings before using `smelt policy sync --force`."
        )
    if copy.current:
        console.print(f"  {copy.name}  up to date")
    else:
        _show_pack_migration(copy, console)
        copy.write()
        console.print(f"  Wrote {copy.name}")
    for schema in outdated_schemas(config):
        schema.write()
        console.print(f"  Updated the schema line in {schema.name}")
    console.print("Policy synchronized.")
    if copy.installed is None:
        console.print(
            f"To adopt the settings, set extends: [{copy.name}] in {config.name}."
        )
    console.print("Run `smelt policy show` to review the project settings.")


def _show_pack_migration(copy: PolicyCopy, console: Console) -> None:
    if copy.installed is None:
        return
    entries = {line.strip() for line in copy.installed.splitlines()}
    moved = sorted(
        rule.code for rule in legacy_pack_rules() if f"{rule.code}: on" in entries
    )
    if moved:
        console.print(
            "These checks are now optional. To keep them, add their sources to extensions, run smelt extensions sync and enable the rules in smelt.yml."
        )
        for code in moved:
            console.print(f"  {code}  package:smelt-cli/{code.partition('/')[0]}")
