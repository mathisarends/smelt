from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .composition import compose_config
from .errors import ConfigError, ConfigIssue
from .source import SourceStore
from .workspace import member_config_files, member_directories

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from .documents import JsonObject

CONFIG_FILENAME = "smelt.yml"
CONFIG_FILENAMES = (CONFIG_FILENAME, "smelt.yaml")
_SKIPPED_DIRECTORIES = frozenset(
    {"venv", "env", "node_modules", "build", "dist", "__pycache__"}
)


def discover_config(start: Path, *, store: SourceStore | None = None) -> Path | None:
    store = store if store is not None else SourceStore()
    current = store.resolve(start)
    for directory in (current, *current.parents):
        for filename in CONFIG_FILENAMES:
            candidate = directory / filename
            if store.is_file(candidate):
                return candidate
    return None


@dataclass(frozen=True, slots=True)
class ConfigFiles:
    project: tuple[Path, ...]
    members: tuple[Path, ...]


def config_files(path: Path, *, store: SourceStore | None = None) -> ConfigFiles:
    view = store if store is not None else SourceStore()
    path = view.resolve(path)
    if (workspace := workspace_of(path, view)) is not None:
        path = workspace[0]
    composed = compose_config(path, view)
    layouts = {reference.path for reference in composed.architecture_files.values()}
    project = tuple(
        dict.fromkeys(file for file in composed.files if file not in layouts)
    )
    members = (
        member_config_files(path.parent, store=view).values()
        if declares_workspace(composed.raw)
        else ()
    )
    return ConfigFiles(project, tuple(file for file in members if file not in project))


def raw_config(path: Path, *, store: SourceStore | None = None) -> JsonObject:
    try:
        raw = compose_config(path, store if store is not None else SourceStore()).raw
    except ConfigError:
        return {}
    return raw if isinstance(raw, dict) else {}


def workspace_of(path: Path, store: SourceStore) -> tuple[Path, str | None] | None:
    if path.name not in CONFIG_FILENAMES:
        return None
    directory = path.parent
    for parent in directory.parents:
        candidate = next(
            (
                parent / name
                for name in CONFIG_FILENAMES
                if store.is_file(parent / name)
            ),
            None,
        )
        if candidate is None:
            continue
        try:
            composed = compose_config(candidate, store)
        except ConfigError as exc:
            raise exc.relative_to(candidate.parent) from exc
        members = [
            entry.path
            for entry in member_directories(parent, store=store)
            if entry.skipped is None
        ]
        relative = directory.relative_to(parent).as_posix()
        if declares_workspace(composed.raw):
            owners = [
                name
                for name in members
                if relative == name or relative.startswith(name + "/")
            ]
            return candidate, max(owners, key=len, default=None)
        if relative in members and "version" not in compose_config(path, store).raw:
            raise ConfigError(
                [
                    ConfigIssue(
                        "project.workspace",
                        "this looks like a member config; set project.workspace: uv in the workspace root",
                    )
                ],
                candidate.as_posix(),
            )
        if relative not in members:
            continue
        return None
    return None


def misplaced_configs(
    root_file: Path, store: SourceStore, *, known: set[Path]
) -> tuple[ConfigIssue, ...]:
    root = root_file.parent
    return tuple(
        ConfigIssue(
            "",
            "ignored config; workspace policy belongs at the root or in a declared member directory",
            candidate.relative_to(root).as_posix(),
        )
        for candidate in sorted(_workspace_config_paths(root, store))
        if candidate not in known
    )


def declares_workspace(raw: dict[str, Any]) -> bool:
    project = raw.get("project")
    return isinstance(project, dict) and project.get("workspace") == "uv"


def _workspace_config_paths(root: Path, store: SourceStore) -> Iterator[Path]:
    inventory = store.yaml_inventory(root)
    if inventory is not None:
        for relative in inventory:
            candidate = root / relative
            if candidate.name in CONFIG_FILENAMES and not any(
                map(_is_skipped, relative.split("/")[:-1])
            ):
                yield candidate
        return
    pending = [root]
    while pending:
        directory = pending.pop()
        for entry in store.iterdir(directory):
            if entry.name in CONFIG_FILENAMES and store.is_file(entry):
                yield entry
            elif (
                not _is_skipped(entry.name)
                and store.is_dir(entry)
                and store.resolve(entry) == entry
            ):
                pending.append(entry)


def _is_skipped(directory: str) -> bool:
    return directory.startswith(".") or directory in _SKIPPED_DIRECTORIES
