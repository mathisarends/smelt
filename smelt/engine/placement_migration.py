from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

from ruamel.yaml.comments import CommentedMap

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .policy_edits import PolicyEdits

_SHARED_PARENT = 2


def layer_places(documents: Sequence[PolicyEdits]) -> dict[str, set[str]]:
    places: dict[str, set[str]] = {}
    for document in documents:
        for name in document.section("layers"):
            places.setdefault(name, set())
    root = _features_root(documents)
    by_name = any(
        "layer_paths" in document.section("features") for document in documents
    )
    modules = _merged(documents, "layer_modules")
    paths = _merged(documents, "feature_paths")
    for name, found in places.items():
        found.update(modules.get(name) or ())
        path = paths.get(name, name if by_name else None)
        if root is not None and path is not None:
            found.add(f"{root}.*.{path}")
        layer_root = _setting(documents, "layer_root")
        if layer_root is not None and not found:
            found.add(f"{layer_root}.{name}")
    return places


def migrate_placement(documents: Sequence[PolicyEdits]) -> None:
    for document in documents:
        _shorten_features(document)
        if _features_root(documents) is not None:
            for name, path in list(document.section("feature_paths").items()):
                if path == name and _is_only_owner(
                    documents, "feature_paths", name=name
                ):
                    document.drop("feature_paths", name)
            _drop_empty(document, "feature_paths")
    package = _layer_package(documents)
    if package is None:
        return
    root = _features_root(documents)
    for document in documents:
        for name in list(document.section("layer_modules")):
            module = f"{package}.{name}"
            if module != root:
                _drop_module(document, name, module)
        _drop_empty(document, "layer_modules")


def _layer_package(documents: Sequence[PolicyEdits]) -> str | None:
    root = _features_root(documents)
    beside_features = root.rpartition(".")[0] if root else None
    declared = _setting(documents, "layer_root")
    if declared is not None and declared == beside_features:
        for document in documents:
            if "layer_root" in document.architecture:
                document.drop("layer_root")
    owners = [document for document in documents if document.section("layers")]
    if declared is not None or root is not None or len(owners) != 1:
        return declared or beside_features
    parents: Counter[str] = Counter()
    for layer, modules in _merged(documents, "layer_modules").items():
        suffix = f".{layer}"
        parents.update(
            module.removesuffix(suffix) for module in modules if module.endswith(suffix)
        )
    package, count = next(iter(parents.most_common(1)), (None, 0))
    if count < _SHARED_PARENT:
        return None
    owners[0].insert_before("layers", "layer_root", package)
    return package


def _features_root(documents: Sequence[PolicyEdits]) -> str | None:
    features = _setting(documents, "features")
    return features.get("root") if isinstance(features, CommentedMap) else features


def _setting(documents: Sequence[PolicyEdits], key: str) -> str | None:
    values = [
        document.architecture[key]
        for document in documents
        if key in document.architecture
    ]
    return values[-1] if values else None


def _merged(documents: Sequence[PolicyEdits], section: str) -> CommentedMap:
    merged = CommentedMap()
    for document in documents:
        merged.update(document.section(section))
    return merged


def _shorten_features(document: PolicyEdits) -> None:
    arch = document.architecture
    features = arch.get("features")
    if not isinstance(features, CommentedMap):
        return
    if "layer_paths" in features:
        document.drop("features", "layer_paths")
    if list(features) != ["root"]:
        return
    comment = features.ca.items.get("root")
    arch["features"] = features["root"]
    if comment is not None:
        arch.ca.items["features"] = comment


def _drop_module(document: PolicyEdits, layer: str, module: str) -> None:
    modules = document.section("layer_modules")[layer]
    if module not in modules:
        return
    if len(modules) == 1:
        document.drop("layer_modules", layer)
    else:
        modules.remove(module)


def _drop_empty(document: PolicyEdits, section: str) -> None:
    if section in document.architecture and not document.architecture[section]:
        document.drop(section)


def _is_only_owner(
    documents: Sequence[PolicyEdits], section: str, *, name: str
) -> bool:
    return sum(name in document.section(section) for document in documents) == 1
