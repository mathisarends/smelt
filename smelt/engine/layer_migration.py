from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from smelt.config.errors import ConfigError, ConfigIssue, did_you_mean

from .policy_document import (
    Migration,
    OriginalPolicy,
    child_mapping,
    load_policy,
    move_entry,
    write_migration,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


class MigrateLayerModules:
    def __init__(self) -> None:
        self._inherited: dict[str, list[str]] = {}

    def __call__(
        self, text: str, effective: Mapping[str, object], *, final: bool
    ) -> Migration:
        raw = effective.get("architecture")
        previous = self._inherited
        self._inherited = _legacy_layer_modules(raw, final=final)
        declares_modules = isinstance(raw, dict) and "modules" in raw
        if not previous and not self._inherited and not declares_modules:
            return Migration(text, ())

        yaml, root = load_policy(text)
        architecture = root.get("architecture")
        if not isinstance(architecture, CommentedMap):
            return Migration(text, ())
        original = OriginalPolicy(text, deepcopy(root))
        architecture = _detach_merged_modules(root, architecture)
        legacy = architecture.pop("modules", None)
        if isinstance(legacy, CommentedMap):
            child_mapping(architecture, "layers")
            if comment := architecture.ca.items.pop("modules", None):
                architecture.ca.items.setdefault("layers", comment)
        layers = raw.get("layers", {}) if isinstance(raw, dict) else {}
        if isinstance(layers, dict):
            for layer in dict.fromkeys((*previous, *self._inherited)):
                spec = layers.get(layer)
                if not isinstance(spec, dict):
                    continue
                explicit = spec.get("modules", [])
                if not isinstance(explicit, list):
                    continue
                desired = self._inherited.get(layer, explicit)
                _write_layer_modules(
                    architecture,
                    layer,
                    desired,
                    inherited=previous.get(layer, explicit),
                    legacy=legacy,
                )
        notes = ["Moved architecture.modules to layer modules lists."]
        return write_migration(
            yaml, root, original, notes=notes if root != original.tree else []
        )


def migrate_architecture(root: CommentedMap, path_key: str) -> None:
    arch = root.get("architecture")
    if not isinstance(arch, CommentedMap):
        return
    layers = arch.get("layers")
    if isinstance(layers, dict):
        for spec in layers.values():
            if isinstance(spec, CommentedMap):
                move_entry(spec, "path", spec, new=path_key)
    if "optional_import_entries" not in arch and "optional_imports" not in arch:
        return
    extras = child_mapping(arch, "optional_imports")
    for policy in extras.values():
        if isinstance(policy, CommentedMap):
            move_entry(policy, "entries", policy, new="add_entries")
    optional = CommentedMap()
    move_entry(arch, "optional_import_entries", optional, new="default_entries")
    optional["extras"] = extras
    arch["optional_imports"] = optional


def split_layer_settings(
    root: CommentedMap, inherited: set[str] | None, *, notes: list[str]
) -> None:
    arch = root.get("architecture")
    if not isinstance(arch, CommentedMap):
        return
    layers = arch.get("layers")
    if not isinstance(layers, CommentedMap):
        return
    inline = [
        (name, row) for name, row in layers.items() if isinstance(row, CommentedMap)
    ]
    for name, row in inline:
        spec = _split_layer(arch, name, row=row)
        if "may_depend_on" in spec:
            layers[name] = spec["may_depend_on"]
            if comment := spec.ca.items.get("may_depend_on"):
                layers.ca.items.setdefault(name, comment)
        elif inherited is not None and name in inherited:
            del layers[name]
        else:
            layers[name] = CommentedSeq()
    if inherited is not None:
        inherited.update(layers)
    if inline:
        if not layers:
            del arch["layers"]
        notes.append(
            "Separated layer dependencies from paths, module bindings and third-party policies."
        )


def _split_layer(arch: CommentedMap, name: str, *, row: CommentedMap) -> CommentedMap:
    sections = {
        "feature_path": "feature_paths",
        "root_path": "root_paths",
        "modules": "layer_modules",
        "third_party": "third_party",
    }
    spec = deepcopy(row)
    for key, section in sections.items():
        if key in spec:
            move_entry(spec, key, child_mapping(arch, section), new=name)
    if unknown := spec.keys() - {"may_depend_on"}:
        key = next(iter(unknown))
        raise ConfigError(
            [ConfigIssue(f"architecture.layers.{name}.{key}", "unknown layer setting")]
        )
    return spec


def _detach_merged_modules(
    root: CommentedMap, architecture: CommentedMap
) -> CommentedMap:
    if "modules" not in architecture or not any(
        "modules" in base for base in architecture.merge
    ):
        return architecture
    explicit = CommentedMap(architecture.items())
    explicit.ca.comment = architecture.ca.comment
    explicit.ca.items.update(architecture.ca.items)
    if architecture.fa.flow_style():
        explicit.fa.set_flow_style()
    root["architecture"] = explicit
    return explicit


def _legacy_layer_modules(raw: object, *, final: bool) -> dict[str, list[str]]:
    if not isinstance(raw, dict) or "modules" not in raw:
        return {}
    legacy = raw["modules"]
    if not isinstance(legacy, dict) or any(
        not isinstance(module, str) or not isinstance(layer, str)
        for module, layer in legacy.items()
    ):
        raise ConfigError(
            [ConfigIssue("architecture.modules", "expected a module-to-layer mapping")]
        )
    layers = raw.get("layers", {})
    if not isinstance(layers, dict):
        return {}
    converted: dict[str, list[str]] = {}
    for module, layer in legacy.items():
        if layer not in layers:
            if final:
                raise ConfigError(
                    [
                        ConfigIssue(
                            f"architecture.modules.{module}",
                            f'unknown layer "{layer}"{did_you_mean(layer, layers)}',
                        )
                    ]
                )
            continue
        spec = layers[layer]
        if not isinstance(spec, dict) or not isinstance(
            explicit := spec.get("modules", []), list
        ):
            raise ConfigError(
                [
                    ConfigIssue(
                        f"architecture.layers.{layer}",
                        "expected a layer mapping with a modules list",
                    )
                ]
            )
        modules = converted.setdefault(layer, list(explicit))
        if module not in modules:
            modules.append(module)
    return converted


def _write_layer_modules(
    architecture: CommentedMap,
    layer: str,
    desired: list[str],
    *,
    inherited: list[str],
    legacy: object,
) -> None:
    layers = architecture.get("layers", {})
    spec = layers.get(layer, {}) if isinstance(layers, dict) else {}
    local = spec.get("modules") if isinstance(spec, dict) else None
    if desired == (inherited if local is None else local):
        return
    modules = deepcopy(local) if isinstance(local, CommentedSeq) else CommentedSeq()
    modules.extend(desired[len(modules) :])
    if isinstance(legacy, CommentedMap):
        for index, module in enumerate(modules):
            if comments := legacy.ca.items.get(module):
                modules.ca.items.setdefault(index, [comments[2], None, None, None])
    destinations = child_mapping(architecture, "layers")
    destination = deepcopy(child_mapping(destinations, layer))
    destination.yaml_set_anchor(None)
    destination["modules"] = modules
    destinations[layer] = destination
