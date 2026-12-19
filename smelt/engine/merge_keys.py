from __future__ import annotations

import re
from copy import deepcopy
from typing import TYPE_CHECKING, NamedTuple

from ruamel.yaml.comments import CommentedMap, CommentedSeq, merge_attrib
from ruamel.yaml.mergevalue import MergeValue

if TYPE_CHECKING:
    from collections.abc import Sequence


class MergeKey(NamedTuple):
    mapping: CommentedMap
    sources: tuple[CommentedMap, ...]
    local: tuple[object, ...]
    position: int
    sequence: bool


def expand_merge_keys(root: CommentedMap) -> tuple[MergeKey, ...]:
    merges: list[MergeKey] = []
    for mapping in _nested_first(root):
        merge = getattr(mapping, merge_attrib, None)
        if not merge:
            continue
        local = tuple(key for key, _ in mapping.non_merged_items())
        sources = tuple(merge)
        merges.append(
            MergeKey(
                mapping,
                sources,
                local,
                position=merge.merge_pos or 0,
                sequence=merge.sequence is not None,
            )
        )
        for source in sources:
            source._ref.clear()
        delattr(mapping, merge_attrib)
        for key, value in list(mapping.items()):
            if key not in local:
                mapping[key] = _detached(value)
    return tuple(merges)


def restore_merge_keys(root: CommentedMap, merges: Sequence[MergeKey]) -> list[str]:
    paths = _paths(root)
    order = {node: index for index, node in enumerate(paths)}
    anchors = {
        anchor.value
        for node in _containers(root)
        if (anchor := node.yaml_anchor()) is not None and anchor.value
    }
    referers = {id(merge.mapping) for merge in merges}
    written: list[str] = []
    for merge in sorted(
        (merge for merge in merges if id(merge.mapping) in order),
        key=lambda merge: order[id(merge.mapping)],
    ):
        mapping = merge.mapping
        inherited: dict[object, tuple[object, CommentedMap]] = {}
        for source in merge.sources:
            for key, value in source.items():
                inherited.setdefault(key, (value, source))
        if any(
            order.get(id(source), len(order)) > order[id(mapping)]
            for source in merge.sources
        ) or any(key not in mapping for key in inherited):
            written.append(paths[id(mapping)])
            continue
        for key in list(mapping):
            if key not in inherited:
                continue
            value, source = inherited[key]
            if mapping[key] == value:
                del mapping[key]
            elif id(mapping[key]) not in referers and _merge_nested(
                mapping[key], value, anchor=_anchor(source, key, anchors=anchors)
            ):
                referers.add(id(mapping[key]))
        position = sum(1 for key in merge.local[: merge.position] if key in mapping)
        _attach_merge(
            mapping, merge.sources, position=position, sequence=merge.sequence
        )
    return written


def _detached(value: object) -> object:
    copy = deepcopy(value)
    for node in _containers(copy):
        if (anchor := node.yaml_anchor()) is not None and anchor.value:
            node.yaml_set_anchor(None)
    return copy


def _merge_nested(local: object, inherited: object, *, anchor: str) -> bool:
    if not isinstance(local, CommentedMap) or not isinstance(inherited, CommentedMap):
        return False
    if any(key not in local for key in inherited):
        return False
    shared = [key for key in local if key in inherited and local[key] == inherited[key]]
    if not shared:
        return False
    for key in shared:
        del local[key]
    current = inherited.yaml_anchor()
    if current is None or not current.value:
        inherited.yaml_set_anchor(anchor, always_dump=True)
    _attach_merge(local, (inherited,), position=0, sequence=False)
    return True


def _anchor(source: CommentedMap, key: object, *, anchors: set[str]) -> str:
    owner = source.yaml_anchor()
    base = owner.value if owner is not None and owner.value else "merged"
    name = re.sub(r"[^\w-]", "_", f"{base}_{key}")
    candidate, suffix = name, 1
    while candidate in anchors:
        suffix += 1
        candidate = f"{name}_{suffix}"
    anchors.add(candidate)
    return candidate


def _attach_merge(
    mapping: CommentedMap,
    sources: Sequence[CommentedMap],
    *,
    position: int,
    sequence: bool,
) -> None:
    if hasattr(mapping, merge_attrib):
        delattr(mapping, merge_attrib)
    merge = MergeValue()
    merge.merge_pos = position
    merge.extend(sources)
    if sequence:
        aliases = CommentedSeq(sources)
        aliases.fa.set_flow_style()
        merge.set_sequence(aliases)
    mapping.add_yaml_merge(merge)


def _paths(root: CommentedMap) -> dict[int, str]:
    paths: dict[int, str] = {}
    seen: set[int] = set()
    pending: list[tuple[object, str]] = [(root, "")]
    while pending:
        node, path = pending.pop()
        if not isinstance(node, CommentedMap | CommentedSeq) or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, CommentedSeq):
            pending.extend(
                (item, f"{path}[{index}]")
                for index, item in reversed(list(enumerate(node)))
            )
            continue
        paths[id(node)] = path
        pending.extend(
            (value, f"{path}.{key}" if path else str(key))
            for key, value in reversed(list(node.non_merged_items()))
        )
    return paths


def _nested_first(root: object) -> list[CommentedMap]:
    found: list[CommentedMap] = []
    _collect(root, found, seen=set())
    return found


def _collect(node: object, found: list[CommentedMap], *, seen: set[int]) -> None:
    if not isinstance(node, CommentedMap | CommentedSeq) or id(node) in seen:
        return
    seen.add(id(node))
    for child in list(node.values()) if isinstance(node, CommentedMap) else node:
        _collect(child, found, seen=seen)
    if isinstance(node, CommentedMap):
        found.append(node)


def _containers(root: object) -> list[CommentedMap | CommentedSeq]:
    found: list[CommentedMap | CommentedSeq] = []
    pending = [root]
    seen: set[int] = set()
    while pending:
        node = pending.pop()
        if not isinstance(node, CommentedMap | CommentedSeq) or id(node) in seen:
            continue
        seen.add(id(node))
        found.append(node)
        pending.extend(node.values() if isinstance(node, CommentedMap) else node)
    return found
