from __future__ import annotations

from typing import TYPE_CHECKING

from smelt import __version__
from smelt.config.schema import update_schema_url
from smelt.config.source import SourceStore

from .policy_document import Migration

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


class MigratedFile:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.original = path.read_bytes()
        self._encoding = (
            "utf-8-sig" if self.original.startswith(b"\xef\xbb\xbf") else "utf-8"
        )
        text = self.original.decode(self._encoding)
        unified = text.replace("\r\n", "\n")
        self._crlf = "\r\n" in text and unified.count("\n") == text.count("\r\n")
        self.before = unified if self._crlf else text
        self.after = self.before
        self.notes: list[str] = []

    def update_schema(self) -> None:
        updated = update_schema_url(self.after, __version__)
        if updated != self.after:
            self.apply(Migration(updated, ("Updated the editor schema URL.",)))

    def apply(self, migration: Migration) -> None:
        self.after = migration.text
        self.notes.extend(migration.notes)

    @property
    def content(self) -> bytes:
        after = self.after.replace("\n", "\r\n") if self._crlf else self.after
        return after.encode(self._encoding)

    @property
    def changed(self) -> bool:
        return self.content != self.original


def preview(files: Mapping[Path, MigratedFile]) -> SourceStore:
    contents = {path: file.content for path, file in files.items()}
    return MigrationPreview(contents)


def shown_path(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name


class MigrationPreview(SourceStore):
    def __init__(self, contents: Mapping[Path, bytes]) -> None:
        self.contents = contents

    def read_bytes(self, path: Path) -> bytes:
        content = self.contents.get(path)
        return content if content is not None else super().read_bytes(path)
