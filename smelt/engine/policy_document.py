from __future__ import annotations

import io
import sys
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.error import YAMLError
from ruamel.yaml.tokens import CommentToken

from smelt.config.errors import ConfigError, ConfigIssue
from smelt.rules.renames import removal_reason

from .merge_keys import expand_merge_keys, restore_merge_keys

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from .merge_keys import MergeKey


@dataclass(frozen=True, slots=True)
class Migration:
    text: str
    notes: tuple[str, ...]
    configured_rules: frozenset[str] = frozenset()


def load_policy(text: str) -> tuple[YAML, CommentedMap]:
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = sys.maxsize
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


class ScalarEdit(NamedTuple):
    line: int
    column: int
    old: str
    new: str


def begin_migration(text: str, root: CommentedMap) -> OriginalPolicy:
    before = deepcopy(root)
    return OriginalPolicy(text, before, expand_merge_keys(root))


def edit_scalars(text: str, changes: Iterable[ScalarEdit]) -> str | None:
    lines = text.splitlines(keepends=True)
    for edit in sorted(set(changes), reverse=True):
        source = lines[edit.line]
        start = edit.column
        if source.startswith("&", start):
            value = source[start:].split(maxsplit=1)[-1]
            start = len(source) - len(value)
        if source.startswith(("'", '"'), start):
            start += 1
        if not source.startswith(edit.old, start):
            return None
        lines[edit.line] = source[:start] + edit.new + source[start + len(edit.old) :]
    return "".join(lines)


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


def drop_removed_rules(root: CommentedMap, notes: list[str]) -> None:
    emptied: list[CommentedMap] = []
    for location, rules in rule_maps(root):
        for name in list(rules):
            if isinstance(name, str) and (reason := removal_reason(name)):
                del rules[name]
                notes.append(
                    f"Removed {location}.{name}: the rule was removed because {reason}."
                )
                if not rules:
                    emptied.append(rules)
    if _is_emptied(root, emptied):
        _reset(root, "rules")
    _tidy_overrides(root, emptied, notes)
    ignore = root.get("ignore")
    for entry in list(ignore) if isinstance(ignore, list) else ():
        name = entry.get("rule") if isinstance(entry, dict) else None
        if isinstance(name, str) and (reason := removal_reason(name)):
            ignore.remove(entry)
            notes.append(
                f"Removed the ignore entry for {name}: the rule was removed because {reason}."
            )
            if not ignore:
                _reset(root, "ignore")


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


def _tidy_overrides(
    root: CommentedMap, emptied: list[CommentedMap], notes: list[str]
) -> None:
    overrides = root.get("overrides")
    scopes = list(_scopes(overrides))
    for key, scope in reversed(scopes):
        if not _is_emptied(scope, emptied):
            continue
        if set(scope) <= {"match", "rules"}:
            del overrides[key]
            notes.append(f"Removed overrides.{key}: it only set removed rules.")
        else:
            _reset(scope, "rules")
    if scopes and not overrides:
        _reset(root, "overrides")


def _scopes(overrides: object) -> Iterator[tuple[object, CommentedMap]]:
    if isinstance(overrides, list):
        overrides = dict(enumerate(overrides))
    if isinstance(overrides, dict):
        for key, scope in overrides.items():
            if isinstance(scope, CommentedMap):
                yield key, scope


def _is_emptied(scope: CommentedMap, emptied: list[CommentedMap]) -> bool:
    return any(scope.get("rules") is rules for rules in emptied)


def _reset(owner: CommentedMap, key: str) -> None:
    owner[key] = type(owner[key])()
    owner.ca.items.pop(key, None)


def _write(yaml: YAML, root: CommentedMap) -> str:
    output = io.StringIO()
    yaml.dump(root, output)
    return output.getvalue()


def _resolved(text: str) -> object:
    loader = YAML(typ="safe", pure=True)
    return loader.load(text)
