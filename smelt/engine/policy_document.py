from __future__ import annotations

import io
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError
from ruamel.yaml.tokens import CommentToken

from smelt.config.errors import ConfigError, ConfigIssue

from .merge_keys import restore_merge_keys

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .merge_keys import MergeKey


@dataclass(frozen=True, slots=True)
class Migration:
    text: str
    notes: tuple[str, ...]
    configured_rules: frozenset[str] = frozenset()


def load_policy(text: str) -> tuple[YAML, CommentedMap]:
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 100
    yaml.indent(mapping=2, sequence=4, offset=2)
    try:
        root = yaml.load(text)
    except YAMLError as exc:
        raise ConfigError([ConfigIssue("", str(exc))]) from exc
    if root is None:
        return yaml, CommentedMap()
    if not isinstance(root, CommentedMap):
        raise ConfigError([ConfigIssue("", "expected a YAML mapping")])
    return yaml, root


class OriginalPolicy(NamedTuple):
    text: str
    tree: CommentedMap
    merges: tuple[MergeKey, ...] = ()


def write_migration(
    yaml: YAML, root: CommentedMap, original: OriginalPolicy, *, notes: list[str]
) -> Migration:
    if root == original.tree:
        return Migration(original.text, tuple(notes))
    output = _write(yaml, root)
    if original.merges:
        restored = restore_merge_keys(root, original.merges)
        candidate = _write(yaml, root)
        if _resolved(candidate) == _resolved(output):
            output = candidate
            notes.extend(
                f"Wrote out {path} without <<: its anchored source changed shape in version 3."
                for path in restored
            )
        else:
            notes.append(
                "Wrote out every << merge: the restored anchors did not resolve "
                "to the same policy."
            )
    return Migration(output, tuple(notes))


def rule_maps(root: CommentedMap) -> Iterator[tuple[str, CommentedMap]]:
    if isinstance(rules := root.get("rules"), CommentedMap):
        yield "rules", rules
    overrides = root.get("overrides")
    if isinstance(overrides, list):
        overrides = dict(enumerate(overrides))
    if isinstance(overrides, dict):
        for name, entry in overrides.items():
            if isinstance(entry, CommentedMap) and isinstance(
                rules := entry.get("rules"), CommentedMap
            ):
                yield f"overrides.{name}.rules", rules


def append_entry(mapping: CommentedMap, key: str, value: object) -> None:
    last = next(reversed(mapping), None) if mapping else None
    comments = mapping.ca.items.get(last) if last is not None else None
    token = comments[2] if comments and len(comments) > 2 else None  # noqa: PLR2004 - ruamel keeps the value comment third
    mapping[key] = value
    if token is None:
        return
    inline, newline, closing = token.value.partition("\n")
    if not inline.strip():
        mapping.ca.items[key] = mapping.ca.items.pop(last)
        return
    if not closing:
        return
    token.value = inline + newline
    mapping.ca.items[key] = [
        None,
        None,
        CommentToken(newline + closing, token.start_mark),
        None,
    ]


def child_mapping(parent: CommentedMap, name: str) -> CommentedMap:
    value = parent.setdefault(name, CommentedMap())
    if not isinstance(value, CommentedMap):
        raise ConfigError(
            [ConfigIssue(name, "expected a mapping; migrate this section manually")]
        )
    return value


def move_entry(
    source: CommentedMap, old: str, target: CommentedMap, *, new: str
) -> None:
    if old not in source:
        return
    if new in target:
        raise ConfigError(
            [
                ConfigIssue(
                    old,
                    f"destination {new} already exists; reconcile the entries manually",
                )
            ]
        )
    index = list(source).index(old) if source is target else len(target)
    comment = source.ca.items.pop(old, None)
    target.insert(index, new, source.pop(old))
    if comment is not None:
        target.ca.items[new] = comment


def _write(yaml: YAML, root: CommentedMap) -> str:
    output = io.StringIO()
    yaml.dump(root, output)
    return output.getvalue()


def _resolved(text: str) -> object:
    loader = YAML(typ="safe", pure=True)
    return loader.load(text)
