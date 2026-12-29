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
    placement = "feature_paths" if arch.get("features") is not None else "root_paths"
    if isinstance(layers := arch.get("layers"), dict):
        for name, layer in layers.items():
            if not isinstance(layer, dict):
                continue
            layers[name] = layer.get("may_depend_on", [])
            for field, section in (
                ("path", placement),
                ("modules", "layer_modules"),
                ("third_party", "third_party"),
            ):
                if value := layer.get(field):
                    entries = arch.setdefault(section, {})
                    if isinstance(entries, dict):
                        entries[name] = value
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
    _expand_layers(arch, prefix, root=root, default=default)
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


def _expand_layers(
    arch: JsonObject, prefix: str, *, root: JsonValue, default: JsonValue
) -> None:
    paths_key, by_name = _placement(arch, prefix)
    layers = arch.get("layers", {})
    if not isinstance(layers, dict):
        _invalid(prefix + "layers", "expected a mapping of layers to target lists")
    paths = _settings(arch, paths_key, prefix=prefix, layers=layers)
    modules = _settings(arch, "layer_modules", prefix=prefix, layers=layers)
    policies = _settings(arch, "third_party", prefix=prefix, layers=layers)
    expanded: JsonObject = {}
    for name, targets in layers.items():
        location = f"{prefix}layers.{name}"
        if not isinstance(targets, list):
            _invalid(
                location,
                "expected a list of layer names. Run smelt config migrate --write to split inline settings",
            )
        layer: JsonObject = {"may_depend_on": targets}
        if name in modules:
            layer["modules"] = modules[name]
        if name in paths or by_name:
            path = paths.get(name, name)
            if not isinstance(path, str) or not (
                DOTTED_NAME.fullmatch(path)
                or (paths_key == "feature_paths" and path == ".")
            ):
                _invalid(
                    f"{prefix}{paths_key}.{name}" if name in paths else location,
                    "expected a dotted layer path",
                )
            layer["path"] = path
        elif name not in modules:
            if root is None:
                _invalid(
                    location,
                    f"set {paths_key}, layer_modules or architecture.layer_root",
                )
            layer["modules"] = [f"{root}.{name}"]
        policy = policies.get(name, {})
        layer["third_party"] = (
            {"default": default} | policy if isinstance(policy, dict) else policy
        )
        expanded[name] = layer
    if "layers" in arch:
        arch["layers"] = expanded


def _placement(arch: JsonObject, prefix: str) -> tuple[str, bool]:
    features = arch.get("features")
    by_name = False
    if isinstance(features, dict) and "layer_paths" in features:
        by_name = True
        options = features.copy()
        if options.pop("layer_paths") != "by_name":
            _invalid(prefix + "features.layer_paths", "expected by_name")
        arch["features"] = options
    paths_key = "feature_paths" if features is not None else "root_paths"
    other = "root_paths" if features is not None else "feature_paths"
    if other in arch:
        _invalid(prefix + other, f"use {paths_key} in this architecture")
    return paths_key, by_name


def _settings(
    arch: JsonObject, key: str, *, prefix: str, layers: JsonObject
) -> JsonObject:
    settings = arch.pop(key, {})
    if not isinstance(settings, dict):
        _invalid(prefix + key, "expected a mapping keyed by layer")
    for name in settings:
        if name not in layers:
            _invalid(f"{prefix}{key}.{name}", f'unknown layer "{name}"')
    return settings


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
