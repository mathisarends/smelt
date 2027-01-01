from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import yaml

from .base_versions import CURRENT_VERSION
from .errors import ConfigError, ConfigIssue, format_loc
from .extended_lists import extended_lists, misplaced_extensions, resolve_extensions
from .models import PackagePolicy
from .replaced_lists import (
    DroppedEntries,
    replaces_option,
    track_dropped,
)
from .rule_options import compile_rules, rule_error
from .workspace import member_raw_issues

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .documents import JsonObject
    from .extended_lists import ExtendedList
    from .source import SourceStore

_MAX_DEPTH = 32
_BASE_FORMS = (
    "each base must be a local relative file path; list several bases to apply "
    "them in order"
)
_PACKAGE_BASES = (
    "bases from installed packages (pkg:) were removed; run `smelt style sync` "
    "and set extends: [.smelt/style.yml] before running `smelt config migrate`"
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
        self.versions: dict[Path, object] = {}
        self.dropped: tuple[DroppedEntries, ...] = ()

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
        raw = store.read_yaml(path)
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
    if (
        isinstance(raw, dict)
        and raw.get("version", composed.raw.get("version")) == CURRENT_VERSION
    ):
        raw = compile_rules(raw, source=source, inherited=composed.raw)
        raw.setdefault("version", CURRENT_VERSION)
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
    version_six: bool = False,
) -> None:
    _check_chain(path, parents)
    source = path.as_posix()
    raw = _read_mapping(path, store, parents)
    _check_tree(raw, (), frozenset(), source=source)
    if "version" in raw:
        composed.versions[path] = raw["version"]
        version_six = raw["version"] == CURRENT_VERSION
    for entry in _bases(raw, source):
        _visit(
            store.resolve(path.parent / entry),
            store,
            parents=(*parents, path),
            composed=composed,
            version_six=version_six,
        )
    if version_six:
        raw = compile_rules(raw, source=source, inherited=composed.raw)
    declared = {k: v for k, v in raw.items() if k != "extends"}
    try:
        own_options, inherited_origins = resolve_extensions(
            declared,
            composed.raw,
            source=source,
            origin=composed.source_for,
        )
    except ConfigError as exc:
        if version_six:
            raise rule_error(exc) from exc
        raise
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
        raw = store.read_yaml(path)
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
                    "built-in presets were removed; list rules individually or extend a base file",
                )
            ],
            source,
        )
    if any(isinstance(entry, str) and entry.startswith("pkg:") for entry in entries):
        raise ConfigError([ConfigIssue("extends", _PACKAGE_BASES)], source)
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
            if key in target:
                _forget_origins(origins, shown)
            if isinstance(value, dict):
                target[key] = {}
                _merge(target[key], value, location, source=source, origins=origins)
            else:
                target[key] = value
            origins[shown] = source
        if isinstance(value, list):
            _list_origins(value, location, source, origins=origins)


def _forget_origins(origins: dict[str, str], shown: str) -> None:
    for old in list(origins):
        if old == shown or old.startswith((shown + ".", shown + "[")):
            del origins[old]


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
