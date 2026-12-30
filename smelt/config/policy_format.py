from __future__ import annotations

from typing import TYPE_CHECKING

from .architecture import EVERYWHERE
from .errors import ConfigError, invalid
from .optional_imports import expand_extras
from .patterns import is_dotted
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
_UNPLACED = {
    "feature_paths": "set feature_paths or layer_modules",
    "root_paths": "set root_paths, layer_modules or architecture.layer_root",
}


def export_policy(data: JsonObject) -> JsonObject:
    arch = data.get("architecture")
    if not isinstance(arch, dict):
        return data
    if isinstance(layers := arch.get("layers"), dict):
        _export_layers(arch, layers)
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


def _export_layers(arch: JsonObject, layers: JsonObject) -> None:
    by_name = arch.get("features") is not None
    placement = "feature_paths" if by_name else "root_paths"
    for name, layer in layers.items():
        if not isinstance(layer, dict):
            continue
        layers[name] = layer.get("may_depend_on", [])
        if by_name and layer.get("path") == name:
            del layer["path"]
        for field, section in (("path", placement), ("modules", "layer_modules")):
            if value := layer.get(field):
                entries = arch.setdefault(section, {})
                if isinstance(entries, dict):
                    entries[name] = value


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
    _expand_layers(arch, prefix)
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


def _expand_layers(arch: JsonObject, prefix: str) -> None:
    rooted = arch.get("layer_root") is not None
    if rooted and not is_dotted(arch["layer_root"]):
        invalid(prefix + "layer_root", "expected a dotted package name")
    paths_key = _placement(arch, prefix)
    layers = _declared_layers(arch, prefix)
    paths = _settings(arch, paths_key, prefix=prefix, layers=layers)
    modules = _settings(arch, "layer_modules", prefix=prefix, layers=layers)
    if paths_key == "feature_paths":
        paths = {name: name for name in layers if is_dotted(name)} | paths
    expanded: JsonObject = {}
    for name, targets in layers.items():
        location = f"{prefix}layers.{name}"
        if not isinstance(targets, list):
            invalid(
                location,
                f"expected a list of layer names. {MIGRATE} to split inline settings",
            )
        placed = name in paths or name in modules or (rooted and is_dotted(name))
        if not placed:
            invalid(location, _UNPLACED[paths_key])
        layer: JsonObject = {"may_depend_on": targets}
        if name in modules:
            layer["modules"] = modules[name]
        if name in paths:
            layer["path"] = _layer_path(paths[name], f"{prefix}{paths_key}.{name}")
        expanded[name] = layer
    if "layers" in arch:
        arch["layers"] = expanded


def _declared_layers(arch: JsonObject, prefix: str) -> JsonObject:
    layers = arch.get("layers", {})
    if not isinstance(layers, dict):
        invalid(prefix + "layers", "expected a mapping of layers to target lists")
    if EVERYWHERE in layers:
        invalid(
            f"{prefix}layers.{EVERYWHERE}",
            f"rename this layer; third_party.{EVERYWHERE} means all layers",
        )
    return layers


def _layer_path(path: JsonValue, location: str) -> JsonValue:
    if not is_dotted(path) and (path != "." or ".feature_paths." not in location):
        invalid(location, "expected a dotted layer path")
    return path


def _placement(arch: JsonObject, prefix: str) -> str:
    features = arch.get("features")
    if isinstance(features, dict) and "layer_paths" in features:
        invalid(
            prefix + "features.layer_paths",
            f"remove it; features place layers by name unless feature_paths differs. {MIGRATE}",
        )
    paths_key, other = "root_paths", "feature_paths"
    if features is not None:
        paths_key, other = other, paths_key
    if other in arch:
        invalid(prefix + other, f"use {paths_key} in this architecture")
    return paths_key


def _settings(
    arch: JsonObject, key: str, *, prefix: str, layers: JsonObject
) -> JsonObject:
    settings = arch.pop(key, {})
    if not isinstance(settings, dict):
        invalid(prefix + key, "expected a mapping keyed by layer")
    for name in settings:
        if name not in layers:
            invalid(f"{prefix}{key}.{name}", f'unknown layer "{name}"')
    return settings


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
