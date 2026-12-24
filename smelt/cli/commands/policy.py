from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.cli.policy_files import (
    PolicyCopy,
    policy_copies,
    project_config,
    ruff_settings,
)
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError, Console
from smelt.config.composition import compose_config
from smelt.config.source import SourceStore
from smelt.config.strict_yaml import load_yaml

if TYPE_CHECKING:
    import argparse
    from pathlib import Path


def policy(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    config = project_config(cwd, args.config)
    if not (config.parent / "pyproject.toml").is_file():
        raise CliError(f"{config.parent} has no pyproject.toml")
    copies = policy_copies(config.parent)
    console.print(f"Smelt Policy {__version__}")
    if args.action == "sync":
        _sync(copies, console, force=args.force)
        return EXIT_OK
    if args.action == "check":
        return check_copies(copies, console)
    for copy in copies:
        console.print(f"  {copy.path.name}  {copy.status}")
    if not all(copy.current for copy in copies):
        console.print("Run `smelt policy sync` to refresh both copies.")
    _show_smelt(config, console)
    _show_ruff(config.parent, console)
    return EXIT_OK


def check_copies(copies: tuple[PolicyCopy, ...], console: Console) -> int:
    outdated = [copy for copy in copies if not copy.current]
    if not outdated:
        console.print("  Smelt and Ruff settings are up to date.")
        return EXIT_OK
    for copy in outdated:
        console.print(f"  {copy.path.name}  {copy.status}")
    if any(copy.status == "modified" for copy in outdated):
        console.print(
            "Sync overwrites edits. Move your own to smelt.yml or the Ruff settings."
        )
    console.print("Run `smelt policy sync` and commit the updated copies.")
    return EXIT_VIOLATIONS


def _sync(copies: tuple[PolicyCopy, ...], console: Console, *, force: bool) -> None:
    for copy in copies:
        if copy.installed is not None and copy.version is None and not force:
            raise CliError(
                f"{copy.path.name} has no policy header. "
                "Back up local settings before using `smelt policy sync --force`."
            )
    for copy in copies:
        if not copy.current:
            copy.write()
            console.print(f"  Wrote {copy.path.name}")
        else:
            console.print(f"  {copy.path.name}  up to date")
    console.print("Policy synchronized.")
    if any(copy.installed is None for copy in copies):
        console.print(
            "To adopt the settings, set extends: [smelt.base.yml] in smelt.yml"
        )
        console.print('and extend = "ruff.base.toml" in [tool.ruff] or your Ruff file.')
    console.print("Run `smelt policy show` to review the project settings.")


def _show_smelt(config: Path, console: Console) -> None:
    if not config.is_file():
        console.print(f"Smelt   {config.name} missing. Run `smelt init`.")
        return
    store = SourceStore()
    composed = compose_config(config, store)
    labels = composed.labels()
    console.print(f"Smelt   {config.name}")
    for path in composed.files:
        if path != config:
            display = labels.get(path.as_posix()) or _display(path, config.parent)
            console.print(f"  extends {display}")
    if not composed.composite:
        console.print("  No base. To use the copy, set extends: [smelt.base.yml]")
    _settings(load_yaml(store.read_text(config)), console)


def _show_ruff(root: Path, console: Console) -> None:
    ruff = ruff_settings(root)
    console.print(f"Ruff    {ruff.path.name}")
    for base in ruff.bases:
        console.print(f"  extends {_display(base, root)}")
    if not ruff.bases:
        console.print('  No base. To use the copy, set extend = "ruff.base.toml"')
    _settings(ruff.settings, console)


def _display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root, walk_up=True).as_posix()
    except ValueError:
        return path.as_posix()


def _settings(data: object, console: Console, prefix: str = "") -> None:
    if not isinstance(data, dict):
        return
    for name, value in data.items():
        if not prefix and name in {"version", "extends", "extend"}:
            continue
        key = f"{prefix}{name}"
        if isinstance(value, dict):
            _settings(value, console, f"{key}.")
        else:
            console.print(
                f"  {key} = {json.dumps(value, ensure_ascii=False, default=str)}"
            )
