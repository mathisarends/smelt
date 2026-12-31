from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from smelt.config.architecture import FeaturesConfig, LayerConfig
from smelt.config.locations import raw_config
from smelt.config.workspace import ArchitectureScope, member_config_files
from smelt.model import ArchitectureModel

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping
    from pathlib import Path

    from smelt.analysis.context import AnalysisContext
    from smelt.config.models import SmeltConfig
    from smelt.model import ModuleInfo

_SHOWN = 5


class LayerChange(NamedTuple):
    before: str | None
    after: str | None


class _Move(NamedTuple):
    source: Path
    layers: Mapping[str, LayerConfig]
    before: ModuleInfo
    after: ModuleInfo


def placement_changes(path: Path, ctx: AnalysisContext) -> list[str]:
    moved: dict[LayerChange, list[str]] = {}
    for move in _moves(path, ctx):
        change = LayerChange(move.before.layer, move.after.layer)
        moved.setdefault(change, []).append(move.after.name)
    return [
        f"Layer changes from {change.before or 'none'} to {change.after or 'none'}: {_listed(modules)}."
        for change, modules in moved.items()
    ]


def layers_new_to_features(path: Path, ctx: AnalysisContext) -> dict[Path, list[str]]:
    found: dict[Path, list[str]] = {}
    for move in _moves(path, ctx):
        layer = move.after.layer
        if layer is None or move.after.central or move.layers[layer].path is not None:
            continue
        names = found.setdefault(move.source, [])
        if layer not in names:
            names.append(layer)
    return found


def has_inline_layers(source: Path) -> bool:
    return bool(_inline_layers(source))


def _moves(path: Path, ctx: AnalysisContext) -> Iterator[_Move]:
    scopes = ctx.architecture_scopes or (
        ArchitectureScope(None, ctx.config, ctx.config.project.root_packages),
    )
    members = member_config_files(path.parent)
    for scope in scopes:
        source = path if scope.member is None else members.get(scope.member)
        layers = _inline_layers(source) if source is not None else None
        if source is None or layers is None:
            continue
        before = _placed_modules(_placed_explicitly(scope.config, layers), scope, ctx)
        after = _placed_modules(scope.config, scope, ctx)
        for module, info in before.items():
            if info.layer != after[module].layer:
                yield _Move(source, layers, info, after[module])


def _inline_layers(source: Path) -> Mapping[str, LayerConfig] | None:
    arch = raw_config(source).get("architecture")
    rows = arch.get("layers") if isinstance(arch, dict) else None
    if not isinstance(arch, dict) or not isinstance(rows, dict):
        return None
    layers: dict[str, LayerConfig] = {}
    for name, row in rows.items():
        if not isinstance(row, dict):
            return None
        path = row.get("feature_path", row.get("root_path"))
        modules = row.get("modules", [])
        if path is None and "modules" not in row:
            modules = [f"{arch.get('layer_root')}.{name}"]
        layers[name] = LayerConfig.model_validate({"path": path, "modules": modules})
    return layers


def _placed_explicitly(
    config: SmeltConfig, layers: Mapping[str, LayerConfig]
) -> SmeltConfig:
    features = config.architecture.features
    if features is not None and features.root is not None:
        features = _without_named_neighbors(features)
    architecture = config.architecture.model_copy(
        update={"features": features, "layer_root": None, "layers": layers}
    )
    return config.model_copy(update={"architecture": architecture})


def _without_named_neighbors(features: FeaturesConfig) -> FeaturesConfig:
    return FeaturesConfig(
        pattern=f"{features.root}.{{feature}}",
        include_modules=features.include_modules,
    )


def _placed_modules(
    config: SmeltConfig, scope: ArchitectureScope, ctx: AnalysisContext
) -> dict[str, ModuleInfo]:
    model = ArchitectureModel.build(
        config, ctx.files.sources, ctx.files.packages, scope=scope.packages
    )
    return {name: info for name, info in model.modules.items() if model.owns(name)}


def _listed(modules: Iterable[str]) -> str:
    names = sorted(modules)
    shown = ", ".join(names[:_SHOWN])
    hidden = len(names) - _SHOWN
    return f"{shown} and {hidden} more" if hidden > 0 else shown
