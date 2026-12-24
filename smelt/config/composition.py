from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import yaml

from .bases import is_package_reference, package_file
from .errors import ConfigError, ConfigIssue, format_loc
from .extended_lists import extended_lists, misplaced_extensions, resolve_extensions
from .models import PackagePolicy
from .replaced_lists import (
    DroppedEntries,
    replaces_option,
    track_dropped,
)
from .strict_yaml import load_yaml
from .workspace import member_raw_issues

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .bases import PackageFile
    from .documents import JsonObject
    from .extended_lists import ExtendedList
    from .source import SourceStore

_MAX_DEPTH = 32
_BASE_FORMS = (
    "each base must be a local relative file path or pkg:<package>/<file> "
    "for a file of an installed package; list several bases to apply them in order"
)


class ConfigComposition:
    def __init__(
        self,
        *,
        raw: Mapping[str, Any] = MappingProxyType({}),
        origins: Mapping[str, str] = MappingProxyType({}),
    ) -> None:
        self.raw = dict(raw)
        self.files: list[Path] = []
        self.origins = dict(origins)
        self.rule_layers: list[dict[str, Any]] = []
        self.rule_sources: list[str] = []
        self.installed: set[Path] = set()
        self.packages: dict[Path, str] = {}
        self.versions: dict[Path, object] = {}
        self.dropped: tuple[DroppedEntries, ...] = ()

    def labels(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for file in self.installed:
            for directory, package in self.packages.items():
                if file.is_relative_to(directory):
                    relative = file.relative_to(directory).as_posix()
                    found[file.as_posix()] = f"pkg:{package}/{relative}"
                    break
        return found

    @property
    def composite(self) -> bool:
        return len(self.files) > 1

    def extended_lists(self) -> tuple[ExtendedList, ...]:
        return extended_lists(self.raw, self.source_for)

    def source_for(self, location: str) -> str | None:
        candidates = [
            key
            for key in self.origins
            if location == key or location.startswith((key + ".", key + "["))
        ]
        return self.origins[max(candidates, key=len)] if candidates else None


def compose_config(path: Path, store: SourceStore) -> ConfigComposition:
    composed = ConfigComposition()
    _visit(store.resolve(path), store, parents=(), composed=composed)
    return composed


def add_member(
    composed: ConfigComposition,
    member: str,
    path: Path,
    *,
    store: SourceStore,
) -> None:
    source = path.as_posix()
    try:
        raw = load_yaml(store.read_text(path))
    except (OSError, UnicodeError) as exc:
        raise ConfigError(
            [ConfigIssue("", f"cannot read {path}: {exc}")], source
        ) from exc
    except yaml.YAMLError as exc:
        raise ConfigError([ConfigIssue("", f"invalid YAML: {exc}")], source) from exc
    raw = {} if raw is None else raw
    issues = member_raw_issues(raw)
    if issues:
        raise ConfigError(issues, source)
    _check_tree(raw, (), frozenset(), source=source)
    if issues := misplaced_extensions(raw):
        raise ConfigError(issues, source)
    _merge(
        composed.raw.setdefault("members", {}),
        {member: raw},
        ("members",),
        source=source,
        origins=composed.origins,
    )
    composed.files.append(path)


def _visit(
    path: Path,
    store: SourceStore,
    *,
    parents: tuple[Path, ...],
    composed: ConfigComposition,
) -> None:
    _check_chain(path, parents)
    source = path.as_posix()
    raw = _read_mapping(path, store, parents)
    _check_tree(raw, (), frozenset(), source=source)
    if "version" in raw:
        composed.versions[path] = raw["version"]
    for entry in _bases(raw, source):
        reference = package_file(entry)
        if reference is None:
            base, reader = store.resolve(path.parent / entry), store
        else:
            base, reader = _installed_file(reference, entry, source), store.installed()
            depth = len(Path(reference.file).parts)
            composed.packages.setdefault(base.parents[depth - 1], reference.package)
        inherited = len(composed.files)
        _visit(
            base,
            reader,
            parents=(*parents, path),
            composed=composed,
        )
        if reference is not None:
            composed.installed.update(composed.files[inherited:])
    declared = {k: v for k, v in raw.items() if k != "extends"}
    own_options, inherited_origins = resolve_extensions(
        declared,
        composed.raw,
        source=source,
        origin=composed.source_for,
    )
    composed.dropped = track_dropped(
        composed.dropped,
        composed.raw,
        own_options,
        source=source,
        origin=composed.source_for,
    )
    _merge(
        composed.raw,
        own_options,
        (),
        source=source,
        origins=composed.origins,
    )
    composed.origins.update(inherited_origins)
    _collect_rules(raw, composed, source=source)
    composed.files.append(path)


def _check_chain(path: Path, parents: tuple[Path, ...]) -> None:
    if path in parents:
        chain = " -> ".join(p.as_posix() for p in (*parents, path))
        message = f"configuration inheritance cycle: {chain}"
    elif len(parents) >= _MAX_DEPTH:
        message = f"configuration inheritance exceeds {_MAX_DEPTH} files"
    else:
        return
    raise ConfigError([ConfigIssue("extends", message)], parents[-1].as_posix())


def _read_mapping(
    path: Path, store: SourceStore, parents: tuple[Path, ...]
) -> JsonObject:
    source = path.as_posix()
    try:
        raw = load_yaml(store.read_text(path))
    except (OSError, UnicodeError) as exc:
        referring = parents[-1].as_posix() if parents else source
        raise ConfigError(
            [ConfigIssue("extends" if parents else "", f"cannot read {path}: {exc}")],
            referring,
        ) from exc
    except yaml.YAMLError as exc:
        raise ConfigError([ConfigIssue("", f"invalid YAML: {exc}")], source) from exc
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError([ConfigIssue("", "the top level must be a mapping")], source)
    return raw


def _installed_file(reference: PackageFile, entry: str, source: str) -> Path:
    found = reference.locate()
    if found is None:
        raise ConfigError(
            [
                ConfigIssue(
                    "extends",
                    f"cannot find {entry}: no import search path entry holds "
                    f"{reference.package}/{reference.file}; install the "
                    "package into the environment that runs smelt",
                )
            ],
            source,
        )
    return found


def _bases(raw: dict[str, Any], source: str) -> list[str]:
    if "extends" not in raw:
        return []
    declared = raw["extends"]
    entries = declared if isinstance(declared, list) else [declared]
    if any(isinstance(entry, str) and entry.startswith("smelt:") for entry in entries):
        raise ConfigError(
            [
                ConfigIssue(
                    "extends",
                    "built-in presets were removed; list rules individually (smelt init --maintainability writes a starting list) or extend a base file",
                )
            ],
            source,
        )
    if (
        not entries
        or not all(_is_base(entry) for entry in entries)
        or len(set(entries)) != len(entries)
    ):
        raise ConfigError([ConfigIssue("extends", _BASE_FORMS)], source)
    return entries


def _is_base(entry: object) -> bool:
    if not isinstance(entry, str) or not entry.strip():
        return False
    if is_package_reference(entry):
        return package_file(entry) is not None
    return not Path(entry).anchor and "://" not in entry


def _collect_rules(
    raw: dict[str, Any], composed: ConfigComposition, *, source: str
) -> None:
    rules = raw.get("rules")
    if isinstance(rules, dict) and rules:
        composed.rule_layers.append(dict(rules))
        composed.rule_sources.append(source)


def _check_tree(
    value: Any, location: tuple[str | int, ...], parents: frozenset[int], *, source: str
) -> None:
    if not isinstance(value, (dict, list)):
        return
    if id(value) in parents:
        raise ConfigError(
            [
                ConfigIssue(
                    format_loc(location), "recursive YAML values are not supported"
                )
            ],
            source,
        )
    ancestors = parents | {id(value)}
    children = value.items() if isinstance(value, dict) else enumerate(value)
    for key, child in children:
        _check_tree(child, (*location, key), ancestors, source=source)


def _merge(
    target: dict[str, Any],
    incoming: dict[str, Any],
    prefix: tuple[str | int, ...],
    *,
    source: str,
    origins: dict[str, str],
) -> None:
    match prefix:
        case ("style",) | ("overrides", _, "style"):
            _drop_replaced_style_reasons(target, incoming, prefix, origins=origins)
    for key, value in incoming.items():
        location = (*prefix, key)
        shown = format_loc(location)
        previous = target.get(key)
        if (
            isinstance(value, dict)
            and isinstance(previous, dict)
            and not replaces_option(location, value, previous)
        ):
            _merge(previous, value, location, source=source, origins=origins)
        else:
            for old in list(origins):
                if old == shown or old.startswith((shown + ".", shown + "[")):
                    del origins[old]
            if isinstance(value, dict):
                target[key] = {}
                _merge(target[key], value, location, source=source, origins=origins)
            else:
                target[key] = value
            origins[shown] = source
        if isinstance(value, list):
            _list_origins(value, location, source, origins=origins)


def _drop_replaced_style_reasons(
    target: dict[str, Any],
    incoming: dict[str, Any],
    prefix: tuple[str | int, ...],
    *,
    origins: dict[str, str],
) -> None:
    previous = target.get("reasons")
    declared = incoming.get("reasons", {})
    if not isinstance(previous, dict) or not isinstance(declared, dict):
        return
    replaced = previous.keys() & incoming.keys() & PackagePolicy.model_fields.keys()
    for name in replaced - declared.keys():
        del previous[name]
        del origins[format_loc((*prefix, "reasons", name))]


def _list_origins(
    values: list[Any],
    prefix: tuple[str | int, ...],
    source: str,
    *,
    origins: dict[str, str],
) -> None:
    for index, value in enumerate(values):
        location = (*prefix, index)
        origins[format_loc(location)] = source
        match value:
            case dict():
                _merge({}, value, location, source=source, origins=origins)
            case list():
                _list_origins(value, location, source, origins=origins)
