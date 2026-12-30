from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any, NamedTuple

from ruamel.yaml.comments import CommentedMap, CommentedSeq, TaggedScalar

from .policy_document import (
    begin_migration,
    entry_column,
    load_policy,
    write_migration,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from .policy_document import Migration


class Removed(NamedTuple):
    value: Any
    comments: tuple[str, ...]


class PolicyEdits:
    def __init__(self, text: str) -> None:
        yaml, root = load_policy(text)
        self._yaml = yaml
        self._root = root
        self._original = begin_migration(text, self._root)
        self.notes: list[str] = []

    @property
    def architecture(self) -> CommentedMap:
        arch = self._root.get("architecture")
        return arch if isinstance(arch, CommentedMap) else CommentedMap()

    @property
    def root_packages(self) -> list[str]:
        project = self._root.get("project")
        packages = (
            project.get("root_packages") if isinstance(project, CommentedMap) else None
        )
        return list(packages) if isinstance(packages, list) else []

    def keep_outside_features(self, layers: Iterable[str]) -> None:
        arch = self.architecture
        if "layers" in arch and "feature_paths" not in arch:
            position = list(arch).index("layers") + 1
            arch.insert(position, "feature_paths", CommentedMap())
        paths = self.open_section("feature_paths")
        for layer in layers:
            paths[layer] = TaggedScalar("null", tag="tag:yaml.org,2002:null")

    def open_section(self, name: str) -> CommentedMap:
        if not isinstance(self._root.get("architecture"), CommentedMap):
            self._root["architecture"] = CommentedMap()
        if not isinstance(self.architecture.get(name), CommentedMap):
            self.architecture[name] = CommentedMap()
        return self.section(name)

    def section(self, name: str) -> CommentedMap:
        value = self.architecture.get(name)
        return value if isinstance(value, CommentedMap) else CommentedMap()

    def insert_before(self, key: str, name: str, value: object) -> None:
        arch = self.architecture
        arch.insert(list(arch).index(key), name, value)

    def has(self, *path: str) -> bool:
        owner: Any = self._root
        for key in path:
            if not isinstance(owner, CommentedMap) or key not in owner:
                return False
            owner = owner[key]
        return True

    def inherit_ignores(self, base: PolicyEdits | None) -> None:
        if base is None:
            self._root["ignore"] = CommentedSeq()
            return
        self._root["ignore"] = deepcopy(base._original.tree["ignore"])
        self.note(
            "Copied inherited ignore entries to keep mirror exceptions local. "
            "Review this list when the base changes."
        )

    def ignore(self, *, rule: str, paths: Iterable[str], reason: str) -> None:
        entry = CommentedMap(rule=rule, paths=list(paths), reason=reason)
        if isinstance(entries := self._root.get("ignore"), CommentedSeq):
            entries.insert(0, entry)
        else:
            self._root["ignore"] = CommentedSeq([entry])

    def drop(self, *path: str) -> None:
        if comments := self.remove("architecture", *path).comments:
            self.note(
                f"Dropped the comment on architecture.{'.'.join(path)}: {' '.join(comments)}"
            )

    def remove(self, *full: str) -> Removed:
        owners = [self._root]
        for key in full[:-1]:
            owners.append(owners[-1][key])
        comments = _take_comments(owners, full)
        successor = _successor(owners, full)
        value = owners[-1].pop(full[-1])
        owners[-1].ca.items.pop(full[-1], None)
        if successor is not None and comments.following:
            comment_before(*successor, comments.following)
        elif lost := " ".join(filter(None, comments.following)):
            self.note(f"Dropped a comment at the end of the file: {lost}")
        return Removed(value, comments.own)

    def take_heading(self, section: str, key: str) -> tuple[str, ...]:
        owner = self._root[section]
        keys = list(owner)
        position = keys.index(key)
        tail = _tail(owner, keys[position - 1]) if position else None
        if tail is None:
            return ()
        kept, gap, heading = str(tail.value).rstrip().rpartition("\n\n")
        if not gap:
            kept, _, heading = heading.partition("\n")
        lines = tuple(filter(None, map(_plain, heading.splitlines())))
        if lines:
            tail.value = f"{kept}\n"
        return lines

    def note(self, text: str) -> None:
        self.notes.append(text)

    def finish(self) -> Migration:
        return write_migration(self._yaml, self._root, self._original, notes=self.notes)


def flow_list(items: Iterable[str]) -> CommentedSeq:
    values = CommentedSeq(items)
    values.fa.set_flow_style()
    return values


def comment_before(owner: CommentedMap, key: str, lines: Iterable[str]) -> None:
    owner.yaml_set_comment_before_after_key(
        key, before="\n".join(lines), indent=entry_column(owner)
    )


class _Comments(NamedTuple):
    own: tuple[str, ...]
    following: tuple[str, ...]


def _take_comments(owners: list[CommentedMap], path: tuple[str, ...]) -> _Comments:
    owner, key = owners[-1], path[-1]
    leading: list[Any] = []
    if len(owners) > 1 and next(iter(owner)) == key and owner.ca.comment:
        leading.extend(owner.ca.comment)
        owner.ca.comment = None
        slots = owners[-2].ca.items.get(path[-2])
        if slots:
            slots[2:] = [None, None]
    _, before, *after = owner.ca.items.get(key) or [None, None]
    tail = _tail(owner, key)
    inline, _, following = (str(tail.value) if tail else "").partition("\n")
    nodes = [*leading, before, *after, owner[key]]
    tokens = {id(token): token for token in _tokens(nodes) if token is not tail}
    texts = [*(str(token.value) for token in tokens.values()), inline]
    lines = "\n".join(texts).splitlines()
    return _Comments(
        tuple(filter(None, map(_plain, lines))),
        tuple(map(_plain, following.splitlines())),
    )


def _tail(owner: Any, key: Any) -> Any:
    value = owner[key]
    is_block = isinstance(value, CommentedMap | CommentedSeq) and not (
        value.fa.flow_style()
    )
    if is_block and value:
        last = next(reversed(value)) if isinstance(value, CommentedMap) else -1
        return _tail(value, last if last != -1 else len(value) - 1)
    slot = 2 if isinstance(owner, CommentedMap) else 0
    return (owner.ca.items.get(key) or [None] * 3)[slot]


def _tokens(node: object) -> Iterator[Any]:
    if isinstance(node, CommentedMap | CommentedSeq):
        yield from _tokens(node.ca.comment)
        entries = node.items() if isinstance(node, CommentedMap) else enumerate(node)
        for key, value in entries:
            yield from _tokens(node.ca.items.get(key))
            yield from _tokens(value)
    elif isinstance(node, list):
        for item in node:
            yield from _tokens(item)
    elif hasattr(node, "start_mark"):
        yield node


def _successor(
    owners: list[CommentedMap], path: tuple[str, ...]
) -> tuple[CommentedMap, str] | None:
    for owner, key in zip(reversed(owners), reversed(path), strict=True):
        keys = list(owner)
        position = keys.index(key) + 1
        if position < len(keys):
            return owner, keys[position]
    return None


def _plain(line: str) -> str:
    return line.strip().removeprefix("#").strip()
