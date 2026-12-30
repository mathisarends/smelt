from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import groupby
from operator import attrgetter
from typing import TYPE_CHECKING, NamedTuple

from .errors import ConfigError, ConfigIssue, format_loc
from .models import PackagePolicy

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import JsonValue

    from .documents import JsonObject

EXTENDABLE_LISTS = (
    "architecture.import_graph.cycles",
    "docs.allow",
    "docs.markdown",
    "project.forbidden_directories",
    "style.dataclass_options",
    "style.forbidden_class_affixes",
    "style.forbidden_names",
    "style.third_party_reexports",
    "tests.forbidden_mock_paths",
)
_EXTEND = "extend"

type _Location = tuple[str | int, ...]


class ResolvedOptions(NamedTuple):
    options: JsonObject
    origins: dict[str, str]


@dataclass(frozen=True, slots=True)
class ListEntry:
    entry: str
    file: str


@dataclass(frozen=True, slots=True)
class ExtendedList:
    key: str
    entries: tuple[ListEntry, ...]

    def displayed(self, display: Callable[[str], str]) -> ExtendedList:
        entries = tuple(replace(item, file=display(item.file)) for item in self.entries)
        return replace(self, entries=entries)

    def to_json(self) -> dict[str, object]:
        return {
            "key": self.key,
            "entries": [
                {"entry": item.entry, "file": item.file} for item in self.entries
            ],
        }

    def summary(self) -> str:
        (base, _), *added = [
            (file, ", ".join(item.entry for item in items))
            for file, items in groupby(self.entries, key=attrgetter("file"))
        ]
        additions = "; ".join(f"{names} from {file}" for file, names in added)
        return f"{self.key} extends {base} with {additions}"


def resolve_extensions(
    options: JsonObject,
    inherited: JsonObject,
    *,
    source: str,
    origin: Callable[[str], str | None],
) -> ResolvedOptions:
    resolve = _ResolveExtensions(origin)
    resolved = resolve(options, inherited, ())
    if resolve.issues:
        raise ConfigError(resolve.issues, source)
    return ResolvedOptions(resolved, resolve.origins)


def misplaced_extensions(options: object) -> list[ConfigIssue]:
    resolve = _ResolveExtensions(None)
    if isinstance(options, dict):
        resolve(options, {}, ())
    return resolve.issues


def extended_lists(
    raw: JsonObject, origin: Callable[[str], str | None]
) -> tuple[ExtendedList, ...]:
    found = []
    for key in EXTENDABLE_LISTS:
        value: JsonValue = raw
        for name in key.split("."):
            value = _mapping(value).get(name)
        entries = _entries(value)
        if entries is None:
            continue
        files = [origin(f"{_list_key(key, value)}[{i}]") for i in range(len(entries))]
        if len(set(files)) > 1:
            items = [
                ListEntry(str(entry), file or "")
                for entry, file in zip(entries, files, strict=True)
            ]
            found.append(ExtendedList(key, tuple(items)))
    return tuple(found)


class _ResolveExtensions:
    def __init__(self, origin: Callable[[str], str | None] | None) -> None:
        self.issues: list[ConfigIssue] = []
        self.origins: dict[str, str] = {}
        self._origin = origin

    def __call__(
        self, incoming: JsonObject, inherited: JsonValue, prefix: _Location
    ) -> JsonObject:
        base = _mapping(inherited)
        resolved: JsonObject = {}
        for key, value in incoming.items():
            location = (*prefix, key)
            previous = base.get(key)
            if not isinstance(value, dict):
                self._check_items(value, location)
                resolved[key] = value
            elif _EXTEND not in value:
                resolved[key] = self(value, previous, location)
            elif self._origin and format_loc(location) in EXTENDABLE_LISTS:
                resolved[key] = self._extended(location, incoming, base)
            elif isinstance(previous, list) or _names_extendable_list(location):
                self._report(location, _MISPLACED)
                resolved[key] = value
            else:
                resolved[key] = self(value, previous, location)
        return resolved

    def _check_items(self, value: JsonValue, location: _Location) -> None:
        if isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    self(item, None, (*location, index))

    def _extended(
        self,
        location: _Location,
        incoming: JsonObject,
        inherited: JsonObject,
    ) -> JsonValue:
        name = str(location[-1])
        key = format_loc(location)
        value = _mapping(incoming[name])
        previous = inherited.get(name)
        entries = _entries(previous)
        reasoned = name in PackagePolicy.model_fields
        if problem := _shape_problem(value, reasoned=reasoned):
            self._report(location, problem)
            return value
        if entries is None:
            self._report(
                location,
                f"extend adds to the list of a base, but no base sets {key}; "
                "write a plain list, or add the base that sets it to extends",
            )
            return value
        added = [entry for entry in _distinct(value[_EXTEND]) if entry not in entries]
        combined = [*entries, *added]
        reason_key = f"{key}.reason"
        if "reason" in value:
            result: JsonValue = {"value": combined, "reason": value["reason"]}
        elif name in _mapping(incoming.get("reasons")):
            result = combined
        elif isinstance(previous, dict):
            result = {"value": combined, "reason": previous["reason"]}
            self._inherit(reason_key, reason_key)
        elif name in (legacy := _mapping(inherited.get("reasons"))):
            result = {"value": combined, "reason": legacy[name]}
            self._inherit(reason_key, format_loc((*location[:-1], "reasons", name)))
        else:
            result = combined
        for index in range(len(entries)):
            self._inherit(
                f"{_list_key(key, result)}[{index}]",
                f"{_list_key(key, previous)}[{index}]",
            )
        if not added and "reason" not in value:
            self._inherit(key, key)
        return result

    def _inherit(self, key: str, declared: str) -> None:
        if self._origin and (source := self._origin(declared)) is not None:
            self.origins[key] = source

    def _report(self, location: _Location, message: str) -> None:
        self.issues.append(ConfigIssue(format_loc(location), message))


_MISPLACED = (
    f"extend works only for {', '.join(EXTENDABLE_LISTS)} in the root "
    "configuration; write the complete list here"
)


def _shape_problem(value: JsonObject, *, reasoned: bool) -> str | None:
    added = value[_EXTEND]
    if (
        not isinstance(added, list)
        or not added
        or not all(isinstance(item, str) for item in added)
    ):
        return "extend must be a non-empty list of strings"
    if value.keys() <= ({_EXTEND, "reason"} if reasoned else {_EXTEND}):
        return None
    if reasoned:
        return "only a reason can stand beside extend; a plain list replaces the inherited one"
    return "extend must be the only key; a plain list replaces the inherited one"


def _names_extendable_list(location: _Location) -> bool:
    return any(
        format_loc(map(str, location[start:])) in EXTENDABLE_LISTS
        for start in range(len(location))
    )


def _distinct(value: JsonValue) -> list[JsonValue]:
    entries: list[JsonValue] = []
    for entry in value if isinstance(value, list) else []:
        if entry not in entries:
            entries.append(entry)
    return entries


def _entries(value: JsonValue) -> list[JsonValue] | None:
    if isinstance(value, dict) and value.keys() == {"value", "reason"}:
        value = value["value"]
    return value if isinstance(value, list) else None


def _list_key(key: str, value: JsonValue) -> str:
    return f"{key}.value" if isinstance(value, dict) else key


def _mapping(value: JsonValue) -> JsonObject:
    return value if isinstance(value, dict) else {}
