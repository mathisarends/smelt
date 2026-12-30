from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from smelt.config.architecture import FeaturesConfig, LayerConfig
from smelt.config.locations import raw_config
from smelt.config.workspace import ArchitectureScope, member_config_files
from smelt.model import ArchitectureModel

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from smelt.analysis.context import AnalysisContext
    from smelt.config.models import SmeltConfig

_SHOWN = 5


class LayerChange(NamedTuple):
    before: str | None
    after: str | None


def placement_changes(path: Path, ctx: AnalysisContext) -> list[str]:
    scopes = ctx.architecture_scopes or (
        ArchitectureScope(None, ctx.config, ctx.config.project.root_packages),
    )
    members = member_config_files(path.parent)
    moved: dict[LayerChange, list[str]] = {}
    for scope in scopes:
        source = path if scope.member is None else members.get(scope.member)
        layers = _inline_layers(source) if source is not None else None
        if layers is None:
            continue
        before = _layer_of_modules(_placed_explicitly(scope.config, layers), scope, ctx)
        after = _layer_of_modules(scope.config, scope, ctx)
        for module, layer in before.items():
            if layer != after[module]:
                moved.setdefault(LayerChange(layer, after[module]), []).append(module)
    return [
        f"Layer changes from {change.before or 'none'} to {change.after or 'none'}: {_listed(modules)}."
        for change, modules in moved.items()
    ]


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


def _layer_of_modules(
    config: SmeltConfig, scope: ArchitectureScope, ctx: AnalysisContext
) -> dict[str, str | None]:
    model = ArchitectureModel.build(
        config, ctx.files.sources, ctx.files.packages, scope=scope.packages
    )
    return {
        name: info.layer for name, info in model.modules.items() if model.owns(name)
    }


def _listed(modules: Iterable[str]) -> str:
    names = sorted(modules)
    shown = ", ".join(names[:_SHOWN])
    hidden = len(names) - _SHOWN
    return f"{shown} and {hidden} more" if hidden > 0 else shown
