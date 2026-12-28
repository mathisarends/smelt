from __future__ import annotations

from typing import TYPE_CHECKING, Never

from .errors import ConfigError, ConfigIssue
from .patterns import DOTTED_NAME

if TYPE_CHECKING:
    from pydantic import JsonValue

    from .documents import JsonObject

_FORMAT_VERSION = 5


def export_policy(data: JsonObject) -> JsonObject:
    arch = data.get("architecture")
    if not isinstance(arch, dict):
        return data
    placement = "feature_path" if arch.get("features") is not None else "root_path"
    if isinstance(layers := arch.get("layers"), dict):
        for layer in layers.values():
            if (
                isinstance(layer, dict)
                and (path := layer.pop("path", None)) is not None
            ):
                layer[placement] = path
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
    default = arch.get("default_third_party") if isinstance(arch, dict) else None
    expanded = members.copy()
    for name, data in members.items():
        if not isinstance(data, dict):
            continue
        member = data.copy()
        if isinstance(default, str):
            _inherit_third_party(member, default)
        expanded[name] = _scope(member, f"members.{name}.")
    return expanded


def _inherit_third_party(member: JsonObject, default: str) -> None:
    arch = member.get("architecture")
    if not isinstance(arch, dict) or "default_third_party" in arch:
        return
    member["architecture"] = arch | {"default_third_party": default}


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
    arch = raw.copy()
    root = arch.pop("layer_root", None)
    if "layer_root" in raw and not (
        isinstance(root, str) and DOTTED_NAME.fullmatch(root)
    ):
        _invalid(prefix + "layer_root", "expected a dotted package name")
    default = arch.pop("default_third_party", "allow")
    if default not in ("deny", "allow"):
        _invalid(prefix + "default_third_party", "expected allow or deny")
    layers = raw.get("layers")
    if isinstance(layers, dict):
        expanded = layers.copy()
        for name, spec in layers.items():
            if isinstance(spec, dict):
                expanded[name] = _layer(spec, name, prefix=prefix, architecture=raw)
        arch["layers"] = expanded
    if isinstance(rows := raw.get("packages"), list):
        arch["packages"] = _targets(rows, prefix + "packages")
    cross = raw.get("cross_feature")
    if isinstance(cross, dict) and isinstance(allow := cross.get("allow"), dict):
        arch["cross_feature"] = cross | {"allow": _edges(allow, prefix)}
    if "optional_import_entries" in raw:
        _invalid(
            prefix + "optional_import_entries",
            "use optional_imports.default_entries in version 5",
        )
    if isinstance(optional := raw.get("optional_imports"), dict):
        arch["optional_imports"] = _extras(optional, prefix + "optional_imports")
    return arch


def _layer(
    spec: JsonObject,
    name: str,
    *,
    prefix: str,
    architecture: JsonObject,
) -> JsonObject:
    location = f"{prefix}layers.{name}"
    layer = spec.copy()
    root = architecture.get("layer_root")
    default = architecture.get("default_third_party", "allow")
    path = "feature_path" if architecture.get("features") is not None else "root_path"
    for field in ("path", "feature_path", "root_path"):
        if field in layer and field != path:
            _invalid(f"{location}.{field}", f"use {path} in this architecture")
    if layer.get("root_path") == ".":
        _invalid(f"{location}.root_path", "'.' requires feature_path")
    if path in layer:
        layer["path"] = layer.pop(path)
    elif root is not None and "modules" not in layer:
        layer["modules"] = [f"{root}.{name}"]
    elif "modules" not in layer:
        _invalid(location, f"set {path}, modules or architecture.layer_root")
    _apply_default(layer, default)
    return layer


def _apply_default(layer: JsonObject, default: JsonValue) -> None:
    policy = layer.get("third_party", {})
    if isinstance(policy, dict):
        layer["third_party"] = {"default": default} | policy


def _edges(allow: JsonObject, prefix: str) -> list[JsonValue]:
    edges: list[JsonValue] = []
    for source, targets in allow.items():
        if not isinstance(targets, list) or not targets:
            _invalid(
                f"{prefix}cross_feature.allow.{source}",
                "expected a non-empty list of feature.layer targets",
            )
        edges.extend({"from": source, "to": target} for target in targets)
    return edges


def _extras(raw: JsonObject, path: str) -> JsonObject:
    entries = raw.get("default_entries", [])
    extras = raw.get("extras")
    if raw.keys() - {"default_entries", "extras"} or not isinstance(extras, dict):
        _invalid(path, "expected extras and optional default_entries in version 5")
    if not isinstance(entries, list) or not all(
        isinstance(v, str) and DOTTED_NAME.fullmatch(v) for v in entries
    ):
        _invalid(path + ".default_entries", "expected a list of dotted module names")
    expanded: JsonObject = {}
    for name, extra in extras.items():
        location = f"{path}.extras.{name}"
        if not isinstance(extra, dict):
            _invalid(location, "expected an extra mapping")
        policy = extra.copy()
        if "entries" in policy and "add_entries" in policy:
            _invalid(location, "choose entries or add_entries, not both")
        additions = policy.pop("add_entries", [])
        if not isinstance(additions, list):
            _invalid(location + ".add_entries", "expected a list of module names")
        policy.setdefault("entries", [*entries, *additions])
        if policy["entries"] == []:
            _invalid(
                location,
                "at least one entry is required after applying default_entries",
            )
        expanded[name] = policy
    return expanded


def _targets(rows: list[JsonValue], path: str) -> JsonObject:
    result: JsonObject = {}
    for index, row in enumerate(rows):
        location = f"{path}[{index}]"
        if not isinstance(row, dict):
            _invalid(location, "expected a policy mapping")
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
        _invalid(path, "expected a package pattern or a non-empty list of patterns")
    return patterns


def _invalid(path: str, message: str) -> Never:
    raise ConfigError([ConfigIssue(path, message)])
