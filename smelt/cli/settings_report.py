from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.config.source import SourceStore
from smelt.engine.migrated_files import shown_path
from smelt.engine.redundant_settings import review_settings

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from smelt.engine.redundant_settings import Location, SettingsReview

    from .policy_files import PolicyCopy
    from .support import Console

_HIDDEN = frozenset({"version", "extends"})


def show_settings(config: Path, console: Console, copy: PolicyCopy) -> None:
    if not config.is_file():
        console.print(f"Smelt   {config.name} missing. Run `smelt init`.")
        return
    config = config.resolve()
    review = review_settings(config)
    console.print(f"Smelt   {config.name}")
    for path in review.bases:
        console.print(f"  extends {_display(path, config.parent)}")
    if not review.bases:
        console.print(f"  No base. To use the copy, set extends: [{copy.name}]")
    count = _show_entries(config, review, console)
    if len(review.redundant) > 1:
        console.print("Member redundancy checks cover rules only.")
    if count:
        console.print(
            f"Redundant settings: {count}. Each repeats a base or a default. "
            "Without them, the resolved policy stays the same."
        )


def show_redundant(config: Path, console: Console) -> bool:
    review = review_settings(config)
    store = SourceStore()
    count = 0
    for file, locations in review.redundant.items():
        if locations:
            console.print(f"Smelt   {shown_path(file, config.parent)}")
        for location, value in _settings(store.read_yaml(file)):
            if _repeats(location, locations):
                count += 1
                console.print(f"  {_setting(location, value)}  (redundant)")
    if count:
        console.print(
            f"Redundant settings: {count}. Each repeats a base or a default. "
            "Delete them. The resolved policy stays the same."
        )
    return count > 0


def _show_entries(config: Path, review: SettingsReview, console: Console) -> int:
    store = SourceStore()
    count = 0
    for file, locations in review.redundant.items():
        if file != config and locations:
            console.print(f"Smelt   {shown_path(file, config.parent)}")
        for location, value in _settings(store.read_yaml(file)):
            repeats = _repeats(location, locations)
            count += repeats
            if repeats or file == config:
                mark = "  (redundant)" if repeats else _note(review, location)
                console.print(f"  {_setting(location, value)}{mark}")
    return count


def _repeats(location: Location, redundant: Iterable[Location]) -> bool:
    return any(location[: len(entry)] == entry for entry in redundant)


def _note(review: SettingsReview, location: Location) -> str:
    if dropped := review.dropped.get(location):
        options = ", ".join(
            f"{key}: {json.dumps(value)}" for key, value in dropped.items()
        )
        return f"  (drops {options})"
    if added := review.extensions.get(location):
        return f"  (use {{extend: {json.dumps(added)}}} to keep future additions)"
    return ""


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
