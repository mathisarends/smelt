from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from smelt.diagnostics.violation import Violation

_PLACEHOLDER = re.compile(r"\{([\w.]+)\}")
_MACHINE_ONLY = frozenset(
    {
        "cycle",
        "members",
        "subject",
        "evidence",
        "usage_scope",
        "fix_blocker",
        "affected_lines",
        "vocabulary_term",
    }
)


_SUPERSEDED = {"modules": "imports_by_package"}


def subject_name(violation: Violation, template: str) -> str:
    values = [
        _text(_lookup(violation.expected, key))
        for key in _PLACEHOLDER.findall(template)
    ]
    if not values or not all(values):
        return ""
    filled = iter(values)
    return _PLACEHOLDER.sub(lambda _match: next(filled), template)


def decision(violation: Violation, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = _text(_lookup(violation.expected, key))
        if value:
            title = key.rsplit(".", maxsplit=1)[-1].replace("_", " ").capitalize()
            return f"{title}: {value}"
    return ""


def machine_only(key: str, expected: Mapping[str, Any]) -> bool:
    named_for_tools = (
        key in _MACHINE_ONLY or key.startswith("automatic_") or key.endswith("_edges")
    )
    return named_for_tools or _SUPERSEDED.get(key, "") in expected


def format_value(value: object) -> str:
    match value:
        case bool():
            return "yes" if value else "no"
        case list() | tuple():
            return ", ".join(map(_format_item, value)) if value else "(none)"
        case Mapping():
            return "; ".join(
                f"{key}: {format_value(item)}" for key, item in value.items()
            )
        case _:
            return str(value)


def _format_item(item: object) -> str:
    if not isinstance(item, Mapping):
        return str(item)
    line = item.get("line")
    if item.get("suggested_import"):
        return str(item["suggested_import"])
    if "importer" in item and "imported" in item:
        details = [f"line {line}"] if line else []
        if item.get("phase"):
            details.append(str(item["phase"]))
        edge = f"{item['importer']} → {item['imported']}"
        return f"{edge} ({', '.join(details)})" if details else edge
    if item.get("path"):
        return f"{item['path']}:{line}" if line else str(item["path"])
    if item.get("kind"):
        label: str | None = str(item["kind"]).lower()
    else:
        label = next(
            (str(item[key]) for key in ("name", "text", "definition") if item.get(key)),
            None,
        )
    if label is None:
        return format_value(item)
    return f"{label} ({line})" if line else label


def _lookup(expected: Mapping[str, object] | None, path: str) -> object:
    value: object = expected
    for key in path.split("."):
        if not isinstance(value, Mapping):
            return None
        value = value.get(key)
    return value


def _text(value: object) -> str:
    if value is None or isinstance(value, bool | Mapping):
        return ""
    if isinstance(value, list | tuple):
        return ", ".join(str(item) for item in value)
    return str(value)
