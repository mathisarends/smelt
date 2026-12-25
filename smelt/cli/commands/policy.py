from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.cli.policy_files import (
    PolicyCopy,
    SchemaLine,
    outdated_schemas,
    policy_copies,
    policy_drift,
    project_config,
    ruff_settings,
)
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError, Console
from smelt.config.composition import compose_config
from smelt.config.source import SourceStore
from smelt.diagnostics.render.machine import github_annotation
from smelt.engine.migrated_files import shown_path
from smelt.engine.redundant_settings import redundant_settings

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable, Iterator, Sequence
    from pathlib import Path

    from smelt.cli.ruff_policy import RuffSettings
    from smelt.engine.redundant_settings import Location

_HIDDEN = frozenset({"version", "extends", "extend"})


def policy(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    config = project_config(cwd, args.config)
    if not (config.parent / "pyproject.toml").is_file():
        raise CliError(f"{config.parent} has no pyproject.toml")
    console.print(f"Smelt Policy {__version__}")
    if args.action == "sync":
        _sync(config, console, force=args.force)
        return EXIT_OK
    copies = policy_copies(config.parent)
    if args.action == "check":
        return report_drift(policy_drift(config, copies), console)
    schemas = outdated_schemas(config)
    _show_files((*copies, *schemas), console)
    if schemas or not all(copy.current for copy in copies):
        console.print("Run `smelt policy sync` to refresh these files.")
    _show_smelt(config, console, copies[0])
    _show_ruff(config.parent, console, copies[1])
    return EXIT_OK


def report_ruff_overrides(
    ruff: RuffSettings, console: Console, *, github: bool = False
) -> None:
    if ruff.file_exceptions:
        console.print(
            f"  {ruff.file_exceptions}  per-file-ignores replaces the shared file exceptions. "
            "Use extend-per-file-ignores to keep them."
        )
    for issue in ruff.overrides:
        if github:
            console.print(github_annotation(issue))
            continue
        location = f"{issue.path}:{issue.line}" if issue.line else issue.path
        console.print(f"  {location}  {issue.message}")
        console.print(f"    {issue.hint}")


def report_drift(drift: Sequence[PolicyCopy | SchemaLine], console: Console) -> int:
    if not drift:
        console.print("  Smelt and Ruff settings are up to date.")
        return EXIT_OK
    _show_files(drift, console)
    if any(file.status == "modified" for file in drift):
        console.print(
            "Sync overwrites edits. Move your own to smelt.yml or the Ruff settings."
        )
    console.print("Run `smelt policy sync` and commit the updated files.")
    return EXIT_VIOLATIONS


def _show_files(files: Iterable[PolicyCopy | SchemaLine], console: Console) -> None:
    for file in files:
        console.print(f"  {file.name}  {file.status}")


def _sync(config: Path, console: Console, *, force: bool) -> None:
    copies = policy_copies(config.parent)
    for copy in copies:
        if copy.installed is not None and copy.version is None and not force:
            raise CliError(
                f"{copy.name} has no policy header. "
                "Back up local settings before using `smelt policy sync --force`."
            )
    for copy in copies:
        if not copy.current:
            copy.write()
            console.print(f"  Wrote {copy.name}")
        else:
            console.print(f"  {copy.name}  up to date")
    for schema in outdated_schemas(config):
        schema.write()
        console.print(f"  Updated the schema line in {schema.name}")
    console.print("Policy synchronized.")
    try:
        ruff = ruff_settings(config.parent)
    except (CliError, OSError, UnicodeError) as exc:
        console.print(f"Could not inspect Ruff settings: {exc}")
    else:
        report_ruff_overrides(ruff, console)
    if any(copy.installed is None for copy in copies):
        console.print(
            f"To adopt the settings, set extends: [{copies[0].name}] in smelt.yml"
        )
        console.print(
            f'and extend = "{copies[1].name}" in [tool.ruff] or your Ruff file.'
        )
    console.print("Run `smelt policy show` to review the project settings.")


def _show_smelt(config: Path, console: Console, copy: PolicyCopy) -> None:
    if not config.is_file():
        console.print(f"Smelt   {config.name} missing. Run `smelt init`.")
        return
    config = config.resolve()
    redundant = redundant_settings(config)
    store = SourceStore()
    composed = compose_config(config, store)
    console.print(f"Smelt   {config.name}")
    for path in composed.files:
        if path != config:
            console.print(f"  extends {_display(path, config.parent)}")
    if not composed.composite:
        console.print(f"  No base. To use the copy, set extends: [{copy.name}]")
    count = 0
    for file, locations in redundant.items():
        if file != config and locations:
            console.print(f"Smelt   {shown_path(file, config.parent)}")
        for location, value in _settings(store.read_yaml(file)):
            repeats = any(location[: len(entry)] == entry for entry in locations)
            count += repeats
            if repeats or file == config:
                mark = "  (redundant)" if repeats else ""
                console.print(f"  {_setting(location, value)}{mark}")
    if count:
        console.print(
            f"Redundant settings: {count}. Each repeats a base or a default. "
            "Without them, the resolved policy stays the same."
        )


def _show_ruff(root: Path, console: Console, copy: PolicyCopy) -> None:
    ruff = ruff_settings(root)
    console.print(f"Ruff    {ruff.path.name}")
    for base in ruff.bases:
        console.print(f"  extends {_display(base, root)}")
    if not ruff.bases:
        console.print(f'  No base. To use the copy, set extend = "{copy.name}"')
    for location, value in _settings(ruff.settings):
        console.print(f"  {_setting(location, value)}")
    if copy.current:
        report_ruff_overrides(ruff, console)


def _display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root, walk_up=True).as_posix()
    except ValueError:
        return path.as_posix()


def _settings(data: object) -> Iterator[tuple[Location, object]]:
    if isinstance(data, dict):
        for name, value in data.items():
            if name not in _HIDDEN:
                yield from _leaves(value, (name,))


def _leaves(value: object, location: Location) -> Iterator[tuple[Location, object]]:
    if isinstance(value, dict) and value:
        for name, child in value.items():
            yield from _leaves(child, (*location, name))
    else:
        yield location, value


def _setting(location: Location, value: object) -> str:
    key = ".".join(map(str, location))
    return f"{key} = {json.dumps(value, ensure_ascii=False, default=str)}"
