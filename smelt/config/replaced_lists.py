from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, NamedTuple

from smelt.config.errors import format_loc
from smelt.config.models import PackagePolicy

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping


@dataclass(frozen=True, slots=True)
class DroppedEntries:
    key: str
    file: str
    entries: tuple[object, ...]
    base: str

    def to_json(self) -> dict[str, object]:
        return {
            "key": self.key,
            "file": self.file,
            "entries": json.loads(json.dumps(self.entries, default=str)),
            "base": self.base,
        }

    def summary(self) -> str:
        names = ", ".join(_entry_text(entry) for entry in self.entries)
        return f"{self.key} in {self.file} drops {names} from {self.base}"


def track_dropped(
    dropped: Iterable[DroppedEntries],
    inherited: Mapping[str, Any],
    incoming: Mapping[str, Any],
    *,
    source: str,
    origin: Callable[[str], str | None],
) -> tuple[DroppedEntries, ...]:
    tracked = list(dropped)
    for key, previous, value in _replacements(inherited, incoming, ()):
        current = _listed(value)
        earlier, tracked = tracked, []
        for item in earlier:
            if item.key == key:
                entries = _missing(item.entries, current)
                tracked.append(replace(item, entries=entries))
            elif not item.key.startswith((key + ".", key + "[")):
                tracked.append(item)
        entries = _missing(_listed(previous) or (), current)
        if entries:
            base = origin(key) or source
            tracked.append(DroppedEntries(key, source, entries, base))
    return tuple(item for item in tracked if item.entries)


def replaces_option(
    location: tuple[str | int, ...],
    value: Mapping[Any, Any],
    previous: Mapping[Any, Any],
) -> bool:
    match location:
        case ("style", name) | ("overrides", _, "style", name) if (
            name in PackagePolicy.model_fields
        ):
            return bool({"value", "reason"} & (previous.keys() | value.keys()))
        case _:
            return False


class _Replacement(NamedTuple):
    key: str
    previous: object
    value: object


def _replacements(
    inherited: Mapping[str, Any],
    incoming: Mapping[str, Any],
    prefix: tuple[str | int, ...],
) -> Iterator[_Replacement]:
    for key, value in incoming.items():
        if key not in inherited:
            continue
        location = (*prefix, key)
        previous = inherited[key]
        if (
            isinstance(value, dict)
            and isinstance(previous, dict)
            and not replaces_option(location, value, previous)
        ):
            yield from _replacements(previous, value, location)
        else:
            yield _Replacement(format_loc(location), previous, value)


def _listed(value: object) -> list[Any] | None:
    if isinstance(value, dict):
        value = value.get("value")
    return value if isinstance(value, list) else None


def _missing(
    entries: Iterable[object], current: list[Any] | None
) -> tuple[object, ...]:
    if current is None:
        return ()
    return tuple(entry for entry in entries if entry not in current)


def _entry_text(entry: object) -> str:
    if isinstance(entry, str) and entry.isprintable():
        return entry
    return json.dumps(entry, default=str)
