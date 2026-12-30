from __future__ import annotations

from typing import TYPE_CHECKING

from .errors import invalid
from .patterns import DOTTED_NAME

if TYPE_CHECKING:
    from .documents import JsonObject


def expand_extras(raw: JsonObject, path: str) -> JsonObject:
    entries = raw.get("default_entries", [])
    extras = raw.get("extras")
    if raw.keys() - {"default_entries", "extras"} or not isinstance(extras, dict):
        invalid(path, "expected extras and optional default_entries in version 5")
    if not isinstance(entries, list) or not all(
        isinstance(v, str) and DOTTED_NAME.fullmatch(v) for v in entries
    ):
        invalid(path + ".default_entries", "expected a list of dotted module names")
    expanded: JsonObject = {}
    for name, extra in extras.items():
        location = f"{path}.extras.{name}"
        if not isinstance(extra, dict):
            invalid(location, "expected an extra mapping")
        policy = extra.copy()
        if "entries" in policy and "add_entries" in policy:
            invalid(location, "choose entries or add_entries, not both")
        additions = policy.pop("add_entries", [])
        if not isinstance(additions, list):
            invalid(location + ".add_entries", "expected a list of module names")
        policy.setdefault("entries", [*entries, *additions])
        if policy["entries"] == []:
            invalid(
                location,
                "at least one entry is required after applying default_entries",
            )
        expanded[name] = policy
    return expanded
