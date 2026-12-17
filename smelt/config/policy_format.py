"""Expand version 4 syntax after composition, before validating effective policy."""

from typing import Any, Never

from smelt.config.errors import ConfigError, ConfigIssue
from smelt.config.patterns import DOTTED_NAME

type _Fields = dict[str, Any]


def expand_policy(raw: _Fields, source: str | None) -> _Fields:
    """Compile each scope independently. Never mutate a YAML alias or inherited input."""
    try:
        version = raw.get("version")
        result = _scope(raw, "") if version == _FORMAT_VERSION else raw.copy()
        members = raw.get("members")
        if isinstance(members, dict):
            result["members"] = members.copy()
            for name, member in members.items():
                if (
                    isinstance(member, dict)
                    and member.get("version", version) == _FORMAT_VERSION
                ):
                    result["members"][name] = _scope(member, f"members.{name}.")
        return result
    except ConfigError as exc:
        raise ConfigError(exc.issues, source) from exc


_FORMAT_VERSION = 4


def _scope(raw: _Fields, prefix: str) -> _Fields:
    scope = raw.copy()
    scope.setdefault("version", _FORMAT_VERSION)
    project = raw.get("project")
    if isinstance(project, dict) and isinstance(project.get("exclude"), dict):
        scope["project"] = project | {
            "exclude": [
                {"path": path, "reason": reason}
                for path, reason in project["exclude"].items()
            ]
        }
    if isinstance(arch := raw.get("architecture"), dict):
        scope["architecture"] = _architecture(arch, prefix + "architecture.")
    if isinstance(rows := raw.get("overrides"), list):
        scope["overrides"] = _targets(rows, prefix + "overrides")
    return scope


def _architecture(raw: _Fields, prefix: str) -> _Fields:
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
        arch["layers"] = layers.copy()
        for name, spec in layers.items():
            if isinstance(spec, dict):
                arch["layers"][name] = _layer(
                    spec, name, prefix=prefix, architecture=raw
                )
    if isinstance(rows := raw.get("packages"), list):
        arch["packages"] = _targets(rows, prefix + "packages")
    cross = raw.get("cross_feature")
    if isinstance(cross, dict) and isinstance(cross.get("allow"), dict):
        arch["cross_feature"] = cross | {"allow": _edges(cross["allow"], prefix)}
    if "optional_import_entries" in raw:
        _invalid(
            prefix + "optional_import_entries",
            "use optional_imports.default_entries in version 4",
        )
    if isinstance(optional := raw.get("optional_imports"), dict):
        arch["optional_imports"] = _extras(optional, prefix + "optional_imports")
    return arch


def _layer(
    spec: _Fields,
    name: str,
    *,
    prefix: str,
    architecture: _Fields,
) -> _Fields:
    location = f"{prefix}layers.{name}"
    layer = spec.copy()
    root = architecture.get("layer_root")
    default = architecture.get("default_third_party", "allow")
    path = "feature_path" if architecture.get("features") is not None else "root_path"
    for field in ("path", "feature_path", "root_path"):
        if field in layer and field != path:
            _invalid(f"{location}.{field}", f"use {path} in this architecture")
    if path in layer:
        layer["path"] = layer.pop(path)
    elif root is not None and "modules" not in layer:
        layer["modules"] = [f"{root}.{name}"]
    elif "modules" not in layer:
        _invalid(location, f"set {path}, modules or architecture.layer_root")
    policy = layer.get("third_party", {})
    if isinstance(policy, dict):
        layer["third_party"] = {"default": default} | policy
    return layer


def _edges(allow: _Fields, prefix: str) -> list[_Fields]:
    edges: list[_Fields] = []
    for source, targets in allow.items():
        if not isinstance(targets, list) or not targets:
            _invalid(
                f"{prefix}cross_feature.allow.{source}",
                "expected a non-empty list of feature.layer targets",
            )
        edges.extend({"from": source, "to": target} for target in targets)
    return edges


def _extras(raw: _Fields, path: str) -> _Fields:
    entries = raw.get("default_entries", [])
    extras = raw.get("extras")
    if raw.keys() - {"default_entries", "extras"} or not isinstance(extras, dict):
        _invalid(path, "expected extras and optional default_entries in version 4")
    if not isinstance(entries, list) or not all(
        isinstance(v, str) and DOTTED_NAME.fullmatch(v) for v in entries
    ):
        _invalid(path + ".default_entries", "expected a list of dotted module names")
    expanded = {}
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


def _targets(rows: list[Any], path: str) -> _Fields:
    result: _Fields = {}
    for index, row in enumerate(rows):
        location = f"{path}[{index}]"
        if not isinstance(row, dict):
            _invalid(location, "expected a policy mapping")
        match = row.get("match")
        targets = [match] if isinstance(match, str) else match
        if (
            not isinstance(targets, list)
            or not targets
            or not all(isinstance(t, str) and t for t in targets)
        ):
            _invalid(
                location + ".match",
                "expected a package pattern or a non-empty list of patterns",
            )
        for target in targets:
            name = f"{target}#{index}" if target in result else target
            result[name] = row | {"match": target}
    return result


def _invalid(path: str, message: str) -> Never:
    raise ConfigError([ConfigIssue(path, message)])
