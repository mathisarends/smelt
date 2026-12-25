from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.cli.policy_files import (
    PolicyCopy,
    SchemaLine,
    SkillVersion,
    outdated_schemas,
    policy_copies,
    policy_drift,
    project_config,
    ruff_settings,
)
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError, Console
from smelt.config.source import SourceStore
from smelt.diagnostics.render.machine import github_annotation
from smelt.engine.migrated_files import shown_path
from smelt.engine.redundant_settings import review_settings

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable, Iterator, Sequence
    from pathlib import Path

    from smelt.cli.ruff_policy import RuffSettings
    from smelt.engine.redundant_settings import Location, SettingsReview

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
    roots = _show_smelt(config, console, copies[0])
    _show_ruff(config.parent, console, copies[1], roots=roots)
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


def report_drift(
    drift: Sequence[PolicyCopy | SchemaLine | SkillVersion], console: Console
) -> int:
    if not drift:
        console.print("  Smelt and Ruff settings are up to date.")
        return EXIT_OK
    _show_files(drift, console)
    if any(file.status == "modified" for file in drift):
        console.print(
            "Sync overwrites edits. Move your own to smelt.yml or the Ruff settings."
        )
    if any(isinstance(file, SkillVersion) for file in drift):
        console.print(
            "Back up local skill edits before running `smelt skill install --force`."
        )
    if any(not isinstance(file, SkillVersion) for file in drift):
        console.print("Run `smelt policy sync` and commit the updated files.")
    return EXIT_VIOLATIONS


def _show_files(
    files: Iterable[PolicyCopy | SchemaLine | SkillVersion], console: Console
) -> None:
    for file in files:
        console.print(f"  {file.name}  {file.status}")


def _sync(config: Path, console: Console, *, force: bool) -> None:
    copies = policy_copies(config.parent)
    for copy in copies:
        if force or copy.installed is None or copy.version is not None:
            continue
        if copy.name in {
            "smelt.base.yml",
            "ruff.base.toml",
        } and copy.installed.startswith("# House Policy "):
            raise CliError(
                "Move old House Policy copies smelt.base.yml and ruff.base.toml aside. "
                "Extend .smelt/base.yml and .smelt/ruff.toml, then run `smelt policy sync` "
                "before `smelt config migrate --review-v5`."
            )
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


def _show_smelt(config: Path, console: Console, copy: PolicyCopy) -> tuple[str, ...]:
    if not config.is_file():
        console.print(f"Smelt   {config.name} missing. Run `smelt init`.")
        return ()
    config = config.resolve()
    review = review_settings(config)
    console.print(f"Smelt   {config.name}")
    for path in review.bases:
        console.print(f"  extends {_display(path, config.parent)}")
    if not review.bases:
        console.print(f"  No base. To use the copy, set extends: [{copy.name}]")
    count = _show_entries(config, review, console)
    if len(review.redundant) > 1:
        console.print(
            "Member redundancy checks cover rules and architecture.default_third_party only."
        )
    if count:
        console.print(
            f"Redundant settings: {count}. Each repeats a base or a default. "
            "Without them, the resolved policy stays the same."
        )
    return review.source_roots


def _show_entries(config: Path, review: SettingsReview, console: Console) -> int:
    store = SourceStore()
    count = 0
    for file, locations in review.redundant.items():
        if file != config and (locations or file in review.inherited):
            console.print(f"Smelt   {shown_path(file, config.parent)}")
        for note in review.inherited.get(file, ()):
            console.print(f"  {note}")
        for location, value in _settings(store.read_yaml(file)):
            repeats = any(location[: len(entry)] == entry for entry in locations)
            count += repeats
            if repeats or file == config:
                mark = "  (redundant)" if repeats else _note(review, location)
                console.print(f"  {_setting(location, value)}{mark}")
    return count


def _note(review: SettingsReview, location: Location) -> str:
    if dropped := review.dropped.get(location):
        options = ", ".join(
            f"{key}: {json.dumps(value)}" for key, value in dropped.items()
        )
        return f"  (drops {options})"
    if added := review.extensions.get(location):
        return f"  (use {{extend: {json.dumps(added)}}} to keep future additions)"
    return ""


def _show_ruff(
    root: Path, console: Console, copy: PolicyCopy, *, roots: tuple[str, ...]
) -> None:
    ruff = ruff_settings(root)
    console.print(f"Ruff    {ruff.path.name}")
    for base in ruff.bases:
        console.print(f"  extends {_display(base, root)}")
    if not ruff.bases:
        console.print(f'  No base. To use the copy, set extend = "{copy.name}"')
    for location, value in _settings(ruff.settings):
        mark = ruff.repetition(location, value)
        console.print(f"  {_setting(location, value)}{mark}")
    if missing := ruff.missing_roots(roots):
        console.print(
            f"  Add these workspace sources to Ruff's src before sorting imports: {json.dumps(missing)}"
        )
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
