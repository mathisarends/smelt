from __future__ import annotations

import textwrap
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, NamedTuple

from smelt.config import ConfigError, ConfigIssue
from smelt.config.architecture import LayerPair

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from smelt.config.architecture import (
        ArchitectureConfig,
        CrossFeatureConfig,
        ThirdPartyPolicy,
    )

type _Relations = Mapping[str, Collection[str]]


class _FeaturePair(NamedTuple):
    source: str
    target: str


def render_architecture(
    architecture: ArchitectureConfig,
    *,
    explicit_external: Collection[str],
    binding_root: str | None,
) -> str:
    root = binding_root or _root(architecture)
    blocks = [f"root {root}"]
    features = architecture.features
    if features is not None:
        package = features.root or ""
        blocks.append(
            "features " + (package.removeprefix(root + ".") if package != root else ".")
        )
    groups = {} if binding_root else _groups(architecture, root)
    if groups:
        blocks.append(_table("groups", groups, operator="="))
    layers = {name: layer.may_depend_on for name, layer in architecture.layers.items()}
    blocks.append(_table("layers", layers))
    blocks.extend(_feature_blocks(architecture.cross_feature))
    external = {
        name: _external_policy(layer.third_party)
        for name, layer in architecture.layers.items()
        if name in explicit_external
    }
    if external:
        blocks.append(_table("external", external))
    return "\n\n".join(blocks) + "\n"


def _root(architecture: ArchitectureConfig) -> str:
    if features := architecture.features:
        if features.root is None or features.include_modules:
            raise _unsupported("use a feature root with child packages")
        return features.root.partition(".")[0]
    roots = {
        binding.prefix.partition(".")[0] for binding in architecture.module_bindings()
    }
    return next(iter(roots)) if len(roots) == 1 else "."


def _groups(architecture: ArchitectureConfig, root: str) -> _Relations:
    groups: dict[str, list[str]] = {}
    for name, layer in architecture.layers.items():
        if architecture.features:
            if layer.path != name:
                raise _unsupported(f"layer {name} has a custom feature path")
        elif layer.path is not None or not layer.modules:
            raise _unsupported(f"layer {name} needs module prefixes under {root}")
        modules = [_relative_module(root, path) for path in layer.modules]
        if modules and (architecture.features or modules != [name]):
            groups[name] = modules
    return groups


def _relative_module(root: str, path: str) -> str:
    if root == ".":
        return path
    if path == root:
        return "."
    if not path.startswith(root + "."):
        raise _unsupported(f"module {path} is outside {root}")
    return path.removeprefix(root + ".")


def _feature_blocks(cross: CrossFeatureConfig) -> list[str]:
    if cross.default != "deny" or cross.pairs():
        raise _unsupported(
            "open or global cross-feature permissions need an explicit design decision"
        )
    if not cross.allow:
        return []
    grants: dict[_FeaturePair, set[LayerPair]] = defaultdict(set)
    for allowance in cross.allow:
        if isinstance(allowance, str):
            raise _unsupported("expected feature.layer pairs")
        edge = allowance.components()
        grants[_FeaturePair(edge.source_feature, edge.target_feature)].add(
            LayerPair(edge.source_layer, edge.target_layer)
        )
    counts: Counter[LayerPair] = Counter()
    for pairs in grants.values():
        counts.update(pairs)
    common = {pair for pair, count in counts.items() if count > len(grants) - count}
    blocks = []
    if common:
        blocks.append(_table("between features", _by_source(sorted(common))))
    blocks.append(_table("dependencies", _by_source(sorted(grants))))
    exceptions = list(_exceptions(grants, common))
    if exceptions:
        blocks.append(_block("exceptions", exceptions))
    return blocks


def _exceptions(
    grants: Mapping[_FeaturePair, set[LayerPair]], common: set[LayerPair]
) -> Iterable[str]:
    for (source, target), pairs in sorted(grants.items()):
        for pair in sorted(pairs ^ common):
            action = "allow" if pair in pairs else "deny"
            yield f"{action} {source}.{pair.source} -> {target}.{pair.target}"


def _by_source(edges: Iterable[_FeaturePair | LayerPair]) -> _Relations:
    targets: dict[str, list[str]] = defaultdict(list)
    for source, target in edges:
        targets[source].append(target)
    return targets


def _external_policy(policy: ThirdPartyPolicy) -> tuple[str, ...]:
    if policy.deny:
        raise _unsupported(
            "a third-party deny list cannot be converted to an allow list"
        )
    return ("*",) if policy.default == "allow" else policy.allow


def _table(name: str, rows: _Relations, *, operator: str = "->") -> str:
    width = max(map(len, rows))
    lines = []
    for source, targets in rows.items():
        prefix = f"{source:<{width}} {operator} "
        lines.extend(
            textwrap.wrap(
                ", ".join(targets) or "[]",
                width=96,
                initial_indent=prefix,
                subsequent_indent=" " * len(prefix),
                break_long_words=False,
                break_on_hyphens=False,
            )
        )
    return _block(name, lines)


def _block(name: str, lines: Iterable[str]) -> str:
    return "\n".join([f"{name} {{", *(f"    {line}" for line in lines), "}"])


def _unsupported(reason: str) -> ConfigError:
    return ConfigError(
        [ConfigIssue("architecture", f"cannot extract this layout safely: {reason}")]
    )
