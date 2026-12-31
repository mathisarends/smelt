from __future__ import annotations

from typing import TYPE_CHECKING

from .base_versions import CURRENT_VERSION
from .errors import ConfigError, invalid
from .layer_placement import expand_layers, export_layers
from .optional_imports import expand_extras
from .rule_options import export_rules
from .third_party import MIGRATE, check_third_party

if TYPE_CHECKING:
    from pydantic import JsonValue

    from .documents import JsonObject

_FORMAT_VERSION = 5
_REMOVED = {
    "default_third_party": f"use third_party, which allows only what it lists. {MIGRATE}",
    "importers": f"list the libraries under the importing modules in third_party. {MIGRATE}",
    "optional_import_entries": "use optional_imports.default_entries in version 5",
}


def export_policy(data: JsonObject) -> JsonObject:
    if data.get("version") == CURRENT_VERSION:
        export_rules(data)
    arch = data.get("architecture")
    if not isinstance(arch, dict):
        return data
    if isinstance(layers := arch.get("layers"), dict):
        export_layers(arch, layers)
    features = arch.get("features")
    if isinstance(features, dict) and features.keys() == {"root"}:
        arch["features"] = features["root"]
    arch.pop("optional_import_entries", None)
    if "optional_imports" in arch:
        arch["optional_imports"] = {"extras": arch["optional_imports"]}
    return data


def expand_policy(raw: JsonObject, source: str | None) -> JsonObject:
    try:
        result = _scope(raw, "")
        members = raw.get("members")
        if isinstance(members, dict):
            result["members"] = _members(members, raw.get("architecture"))
        return result
    except ConfigError as exc:
        raise ConfigError(exc.issues, source) from exc


def _members(members: JsonObject, arch: JsonValue) -> JsonObject:
    closed = isinstance(arch, dict) and arch.get("third_party") is not None
    expanded = members.copy()
    for name, data in members.items():
        if not isinstance(data, dict):
            continue
        member = data.copy()
        if closed and isinstance(local := member.get("architecture"), dict):
            member["architecture"] = {"third_party": {}} | local
        expanded[name] = _scope(member, f"members.{name}.")
    return expanded


def _scope(raw: JsonObject, prefix: str) -> JsonObject:
    scope = raw.copy()
    scope.setdefault("version", _FORMAT_VERSION)
    project = raw.get("project")
    if isinstance(project, dict) and isinstance(
        exclude := project.get("exclude"), dict
    ):
        scope["project"] = project | {
            "exclude": [
                {"path": path, "reason": reason} for path, reason in exclude.items()
            ]
        }
    if isinstance(arch := raw.get("architecture"), dict):
        scope["architecture"] = _architecture(arch, prefix + "architecture.")
    if isinstance(rows := raw.get("overrides"), list):
        scope["overrides"] = _targets(rows, prefix + "overrides")
    return scope


def _architecture(raw: JsonObject, prefix: str) -> JsonObject:
    for key, message in _REMOVED.items():
        if key in raw:
            invalid(prefix + key, message)
    arch = raw.copy()
    if isinstance(features := raw.get("features"), str):
        arch["features"] = {"root": features}
    expand_layers(arch, prefix)
    if raw.get("third_party") is not None:
        check_third_party(arch, prefix)
    if isinstance(rows := raw.get("packages"), list):
        arch["packages"] = _targets(rows, prefix + "packages")
    cross = raw.get("cross_feature")
    if isinstance(cross, dict) and isinstance(allow := cross.get("allow"), dict):
        arch["cross_feature"] = cross | {"allow": _edges(allow, prefix)}
    if isinstance(optional := raw.get("optional_imports"), dict):
        arch["optional_imports"] = expand_extras(optional, prefix + "optional_imports")
    return arch


def _edges(allow: JsonObject, prefix: str) -> list[JsonValue]:
    edges: list[JsonValue] = []
    for source, targets in allow.items():
        if not isinstance(targets, list) or not targets:
            invalid(
                f"{prefix}cross_feature.allow.{source}",
                "expected a non-empty list of feature.layer targets",
            )
        edges.extend({"from": source, "to": target} for target in targets)
    return edges


def _targets(rows: list[JsonValue], path: str) -> JsonObject:
    result: JsonObject = {}
    for index, row in enumerate(rows):
        location = f"{path}[{index}]"
        if not isinstance(row, dict):
            invalid(location, "expected a policy mapping")
        for target in _patterns(row.get("match"), location + ".match"):
            name = f"{target}#{index}" if target in result else target
            result[name] = row | {"match": target}
    return result


def _patterns(match: JsonValue, path: str) -> list[str]:
    declared = [match] if isinstance(match, str) else match
    patterns = (
        [pattern for pattern in declared if isinstance(pattern, str) and pattern]
        if isinstance(declared, list)
        else []
    )
    if not patterns or patterns != declared:
        invalid(path, "expected a package pattern or a non-empty list of patterns")
    return patterns
