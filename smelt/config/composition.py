"""Explicit policy composition from named bases, independent of configuration defaults."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from smelt.config.bases import is_package_reference, package_file
from smelt.config.errors import ConfigError, ConfigIssue, format_loc
from smelt.config.models import PackagePolicy
from smelt.config.workspace import member_raw_issues

if TYPE_CHECKING:
    from collections.abc import Callable

    from smelt.config.source import SourceStore

_MAX_DEPTH = 32
_BASE_FORMS = (
    "each base must be a local relative file path or pkg:<package>/<file> "
    "for a file of an installed package; list several bases to apply them in order"
)


@dataclass(slots=True)
class ConfigComposition:
    raw: dict[str, Any] = field(default_factory=dict)
    files: list[Path] = field(default_factory=list)
    origins: dict[str, str] = field(default_factory=dict)
    rule_layers: list[dict[str, Any]] = field(default_factory=list)
    rule_sources: list[str] = field(default_factory=list)
    # Bases read from installed packages; they belong to no project.
    installed: set[Path] = field(default_factory=set)
    # The directory of each installed package a base came from, by package name.
    packages: dict[Path, str] = field(default_factory=dict)
    # The version each file declares; only the project's own one is validated.
    versions: dict[Path, object] = field(default_factory=dict)

    def labels(self) -> dict[str, str]:
        """The ``pkg:<package>/<file>`` name of each installed base, by its path."""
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
        """Whether values can come from more than one file."""
        return len(self.files) > 1

    def source_for(self, location: str) -> str | None:
        candidates = [
            key
            for key in self.origins
            if location == key or location.startswith((key + ".", key + "["))
        ]
        return self.origins[max(candidates, key=len)] if candidates else None


def compose_config(
    path: Path, store: SourceStore, parse_yaml: Callable[[str], object]
) -> ConfigComposition:
    """Read each file's bases first; merge raw values before applying any defaults."""
    composed = ConfigComposition()
    _visit(store.resolve(path), store, parse_yaml, parents=(), composed=composed)
    return composed


def add_member(
    composed: ConfigComposition,
    member: str,
    path: Path,
    *,
    store: SourceStore,
    parse_yaml: Callable[[str], object],
) -> None:
    """Place a member's own config under ``members.<path>``; it inherits the root."""
    source = path.as_posix()
    try:
        raw = parse_yaml(store.read_text(path))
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
    parse_yaml: Callable[[str], object],
    *,
    parents: tuple[Path, ...],
    composed: ConfigComposition,
) -> None:
    source = path.as_posix()
    if path in parents:
        chain = " -> ".join(p.as_posix() for p in (*parents, path))
        raise ConfigError(
            [ConfigIssue("extends", f"configuration inheritance cycle: {chain}")],
            parents[-1].as_posix(),
        )
    if len(parents) >= _MAX_DEPTH:
        raise ConfigError(
            [
                ConfigIssue(
                    "extends", f"configuration inheritance exceeds {_MAX_DEPTH} files"
                )
            ],
            parents[-1].as_posix(),
        )
    try:
        raw = parse_yaml(store.read_text(path))
    except (OSError, UnicodeError) as exc:
        referring = parents[-1].as_posix() if parents else source
        raise ConfigError(
            [ConfigIssue("extends" if parents else "", f"cannot read {path}: {exc}")],
            referring,
        ) from exc
    except yaml.YAMLError as exc:
        raise ConfigError([ConfigIssue("", f"invalid YAML: {exc}")], source) from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError([ConfigIssue("", "the top level must be a mapping")], source)
    _check_tree(raw, (), frozenset(), source=source)
    if "version" in raw:
        composed.versions[path] = raw["version"]
    for entry in _bases(raw, source):
        reference = package_file(entry)
        if reference is None:
            base, reader = store.resolve(path.parent / entry), store
        else:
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
            base, reader = found, store.installed()
            depth = len(Path(reference.file).parts)
            composed.packages.setdefault(found.parents[depth - 1], reference.package)
        inherited = len(composed.files)
        _visit(
            base,
            reader,
            parse_yaml,
            parents=(*parents, path),
            composed=composed,
        )
        if reference is not None:
            composed.installed.update(composed.files[inherited:])
    own_options = {k: v for k, v in raw.items() if k != "extends"}
    _merge(
        composed.raw,
        own_options,
        (),
        source=source,
        origins=composed.origins,
    )
    _collect_rules(raw, composed, source=source)
    composed.files.append(path)


def _bases(raw: dict[str, Any], source: str) -> list[str]:
    """The bases a file extends, in the order they apply."""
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
    """Keep each file's rules map so a later file's selection can replace it."""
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
            and not _replace_style_value(location, value, previous)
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
    """Keep legacy reasons attached to the option value they originally explained."""
    previous = target.get("reasons")
    declared = incoming.get("reasons", {})
    if not isinstance(previous, dict) or not isinstance(declared, dict):
        return
    replaced = previous.keys() & incoming.keys() & PackagePolicy.model_fields.keys()
    for name in replaced - declared.keys():
        del previous[name]
        del origins[format_loc((*prefix, "reasons", name))]


def _replace_style_value(
    location: tuple[str | int, ...], value: dict[Any, Any], previous: dict[Any, Any]
) -> bool:
    """A reason belongs to the whole style option written by one file."""
    match location:
        case ("style", name) | ("overrides", _, "style", name) if (
            name in PackagePolicy.model_fields
        ):
            return bool({"value", "reason"} & (previous.keys() | value.keys()))
        case _:
            return False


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
        if isinstance(value, dict):
            _merge({}, value, location, source=source, origins=origins)
        elif isinstance(value, list):
            _list_origins(value, location, source, origins=origins)
