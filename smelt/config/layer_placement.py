from __future__ import annotations

from typing import TYPE_CHECKING

from .architecture import EVERYWHERE
from .errors import invalid
from .patterns import is_dotted
from .third_party import MIGRATE

if TYPE_CHECKING:
    from pydantic import JsonValue

    from .documents import JsonObject

_UNPLACED = {
    "feature_paths": "set feature_paths or layer_modules",
    "root_paths": "set root_paths, layer_modules or architecture.layer_root",
}


def export_layers(arch: JsonObject, layers: JsonObject) -> None:
    by_name = arch.get("features") is not None
    placement = "feature_paths" if by_name else "root_paths"
    for name, layer in layers.items():
        if not isinstance(layer, dict):
            continue
        layers[name] = layer.get("may_depend_on", [])
        if by_name and is_dotted(name) and layer.get("path") is None:
            _placements(arch, placement)[name] = None
        if by_name and layer.get("path") == name:
            del layer["path"]
        for field, section in (("path", placement), ("modules", "layer_modules")):
            if value := layer.get(field):
                _placements(arch, section)[name] = value


def expand_layers(arch: JsonObject, prefix: str) -> None:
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
            path = _layer_path(paths[name], f"{prefix}{paths_key}.{name}")
            if path is None and name not in modules:
                _check_named_neighbor(arch, name, prefix)
            layer["path"] = path
        expanded[name] = layer
    if "layers" in arch:
        arch["layers"] = expanded


def _check_named_neighbor(arch: JsonObject, layer: str, prefix: str) -> None:
    features = arch.get("features")
    root = features.get("root") if isinstance(features, dict) else None
    features_root = root if isinstance(root, str) else ""
    package = arch.get("layer_root") or features_root.rpartition(".")[0]
    if not package or not is_dotted(layer) or f"{package}.{layer}" == features_root:
        invalid(
            f"{prefix}feature_paths.{layer}",
            f"null leaves this layer without modules; set layer_modules.{layer}",
        )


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
    if ".feature_paths." in location and path in (None, "."):
        return path
    if not is_dotted(path):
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


def _placements(arch: JsonObject, section: str) -> JsonObject:
    entries = arch.setdefault(section, {})
    return entries if isinstance(entries, dict) else {}
