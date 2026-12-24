from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any, override

from smelt.config.source import SourceStore

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator
    from pathlib import Path


class ConfigDrafts(SourceStore):
    def __init__(self) -> None:
        self._documents: dict[Path, Any] = {}
        self._answers: dict[tuple[object, ...], Any] = {}

    def document(self, path: Path) -> Any:
        if path not in self._documents:
            self._documents[path] = super().read_yaml(path)
        return self._documents[path]

    def value(self, path: Path, location: Iterable[Any]) -> Any:
        return _value(self.document(path), location)

    def without(
        self, entries: Iterable[tuple[Path, tuple[Any, ...]]]
    ) -> dict[Path, Any]:
        before: dict[Path, Any] = {}
        for path, (*parents, key) in entries:
            if path not in before:
                before[path] = self.document(path)
                self._documents[path] = deepcopy(before[path])
            del self.value(path, parents)[key]
        return before

    def restore(self, documents: dict[Path, Any]) -> None:
        self._documents |= documents

    @override
    def read_yaml(self, path: Path) -> object:
        return deepcopy(self.document(path))

    @override
    def read_bytes(self, path: Path) -> bytes:
        return self._once(super().read_bytes, path)

    @override
    def resolve(self, path: Path) -> Path:
        return self._once(super().resolve, path)

    @override
    def is_file(self, path: Path) -> bool:
        return self._once(super().is_file, path)

    @override
    def is_dir(self, path: Path) -> bool:
        return self._once(super().is_dir, path)

    @override
    def exists(self, path: Path) -> bool:
        return self._once(super().exists, path)

    @override
    def iterdir(self, path: Path) -> Iterator[Path]:
        yield from self._once(self._listed, path)

    @override
    def glob(self, path: Path, pattern: str) -> Iterator[Path]:
        yield from self._once(self._matching, path, pattern)

    def _listed(self, path: Path) -> tuple[Path, ...]:
        return tuple(super().iterdir(path))

    def _matching(self, path: Path, pattern: str) -> tuple[Path, ...]:
        return tuple(super().glob(path, pattern))

    def _once[*Question, Answer](
        self, ask: Callable[[*Question], Answer], *question: *Question
    ) -> Answer:
        key = (ask.__name__, *question)
        if key not in self._answers:
            self._answers[key] = ask(*question)
        answer: Answer = self._answers[key]
        return answer


def _value(document: Any, location: Iterable[Any]) -> Any:
    for key in location:
        document = document[key]
    return document
