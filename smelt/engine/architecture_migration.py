from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from smelt.config import ConfigError, ConfigIssue, load_config

from .architecture_export import render_architecture
from .migrated_files import MigratedFile, MigrationPreview
from .policy_document import (
    begin_migration,
    child_mapping,
    load_policy,
    write_migration,
)

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig
    from smelt.config.architecture import ArchitectureConfig

_TARGET = ".smelt/architecture.smelt"
_EXTRACTED = (
    "layers",
    "layer_root",
    "feature_paths",
    "root_paths",
    "third_party",
    "cross_feature",
)


@dataclass(frozen=True, slots=True)
class ArchitectureExtraction:
    policy: MigratedFile
    target: Path
    text: str


def extract_architecture(path: Path) -> ArchitectureExtraction:
    path = path.resolve()
    policy = MigratedFile(path)
    yaml, document = load_policy(policy.before)
    original = begin_migration(policy.before, document)
    section = document.get("architecture")
    if isinstance(section, str) or (isinstance(section, dict) and "file" in section):
        raise _error("the policy already references an architecture file")
    if not isinstance(section, dict) or not section.get("layers"):
        raise _error("select a policy with locally defined layers")
    loaded = load_config(path)
    architecture = _selected_architecture(loaded)
    if architecture.features and all(
        layer.path is None for layer in architecture.layers.values()
    ):
        architecture = architecture.model_copy(update={"features": None})
    else:
        section.pop("features", None)
    root = section.get("layer_root")
    keep_bindings = isinstance(root, str) and any(
        binding.prefix.partition(".")[0] != root.partition(".")[0]
        for binding in architecture.module_bindings()
    )
    layout = render_architecture(
        architecture,
        explicit_external=section.get("third_party", {}),
        binding_root=root if keep_bindings else None,
    )
    if not keep_bindings:
        section.pop("layer_modules", None)
    for field in _EXTRACTED:
        section.pop(field, None)
    if section:
        child_mapping(document, "architecture").insert(0, "file", _TARGET)
    else:
        document["architecture"] = _TARGET
    policy.apply(write_migration(yaml, document, original, notes=[]))
    layout = _preserved_comments(policy) + layout
    result = ArchitectureExtraction(policy, path.parent / _TARGET, layout)
    _validate(result, loaded)
    return result


def _selected_architecture(loaded: LoadedConfig) -> ArchitectureConfig:
    if loaded.member is None:
        return loaded.config.architecture
    member = loaded.config.members[loaded.member]
    if member.architecture is None:
        raise _error("select a workspace member with a local architecture")
    return member.architecture


def _preserved_comments(policy: MigratedFile) -> str:
    removed = _comments(policy.before) - _comments(policy.after)
    return "".join(f"{line}\n" for line in removed.elements())


def _comments(text: str) -> Counter[str]:
    return Counter(
        line[line.index("#") :].rstrip() for line in text.splitlines() if "#" in line
    )


def _validate(extraction: ArchitectureExtraction, loaded: LoadedConfig) -> None:
    policy = extraction.policy
    target = extraction.target
    if target.resolve() != target:
        raise _error("the output directory and file must not be symbolic links")
    store = MigrationPreview(
        {policy.path: policy.content, target: extraction.text.encode("utf-8")}
    )
    proposed = load_config(policy.path, store=store)
    if _effective(loaded) != _effective(proposed):
        raise _error("reloading the extracted file would change the effective policy")


def _effective(loaded: LoadedConfig) -> str:
    data = loaded.config.model_dump(mode="json", by_alias=True)
    for scope in (data, *data["members"].values()):
        if architecture := scope.get("architecture"):
            architecture["cross_feature"]["allow"].sort(key=_sort_key)
    return json.dumps(data, sort_keys=True)


def _sort_key(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def _error(message: str) -> ConfigError:
    return ConfigError([ConfigIssue("architecture", message)])
