from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from smelt.diagnostics.violation import Violation

_PLACEHOLDER = re.compile(r"\{([\w.]+)\}")
# Keys of "expected" that only machine readers need; the message or hint says the same.
_MACHINE_ONLY = frozenset(
    {
        "cycle",
        "members",
        "subject",
        "evidence",
        "usage_scope",
        "fix_blocker",
        "affected_lines",
    }
)


def subject_name(violation: Violation, template: str) -> str:
    """``template`` with its braces filled from the finding's ``expected`` data.

    A key such as ``{class}`` or ``{evidence.type}`` names a value; the result is
    empty when the template names none or the finding lacks one of them.
    """
    values = [
        _text(_lookup(violation.expected, key))
        for key in _PLACEHOLDER.findall(template)
    ]
    if not values or not all(values):
        return ""
    filled = iter(values)
    return _PLACEHOLDER.sub(lambda _match: next(filled), template)


def decision(violation: Violation, keys: tuple[str, ...]) -> str:
    """The first of ``keys`` the finding carries, as ``Key: value``; else empty."""
    for key in keys:
        value = _text(_lookup(violation.expected, key))
        if value:
            title = key.rsplit(".", maxsplit=1)[-1].replace("_", " ").capitalize()
            return f"{title}: {value}"
    return ""


def machine_only(key: str, expected: Mapping[str, Any]) -> bool:
    """Evidence that JSON carries and the text report leaves out.

    ``automatic_*`` flags state a constant fact. ``*_edges`` keys hold the
    hashes and witnesses that keep debt fingerprints stable.
    """
    return (
        key in _MACHINE_ONLY
        or key.startswith("automatic_")
        or key.endswith("_edges")
        or _SUPERSEDED.get(key, "") in expected
    )


def format_value(value: object) -> str:
    """``value`` as the text report shows it: yes/no, a list or ``key: value`` pairs."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list | tuple):
        return ", ".join(_format_item(item) for item in value) if value else "(none)"
    if isinstance(value, Mapping):
        return "; ".join(f"{key}: {format_value(item)}" for key, item in value.items())
    return str(value)


# Keys of "expected" that another key lists in the form a reader acts on.
_SUPERSEDED = {"modules": "imports_by_package"}


def _format_item(item: object) -> str:
    """One entry of a list; an object becomes the part a reader acts on.

    ``for (36)``, ``Settings (26)``, ``tests/test_a.py:1``, an import edge with
    its line, or the suggested import; any other object lists its fields.
    """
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
