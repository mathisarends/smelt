from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.config import ConfigError
from smelt.config.schema import update_schema_url
from smelt.config.source import SourceStore

from .policy_document import Migration

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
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


class InstalledBases(SourceStore):
    def __init__(self, convert: Callable[[str], Migration]) -> None:
        self._convert = convert
        self.outdated: set[Path] = set()

    def installed(self) -> SourceStore:
        return self

    def read_bytes(self, path: Path) -> bytes:
        text = super().read_bytes(path).decode("utf-8-sig")
        try:
            converted = self._convert(text).text
        except ConfigError as exc:
            raise ConfigError(exc.issues, path.as_posix()) from exc
        if converted != text:
            self.outdated.add(path)
        return converted.encode()


@dataclass(frozen=True, slots=True)
class MigratedConfig:
    files: Mapping[Path, MigratedFile]
    bases: InstalledBases

    def preview(self) -> SourceStore:
        return preview(self.files, self.bases)


def preview(files: Mapping[Path, MigratedFile], bases: SourceStore) -> SourceStore:
    contents = {path: file.content for path, file in files.items()}
    return _Preview(contents, bases)


def shown_path(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name


class _Preview(SourceStore):
    def __init__(self, contents: Mapping[Path, bytes], bases: SourceStore) -> None:
        self._contents = contents
        self._bases = bases

    def installed(self) -> SourceStore:
        return self._bases

    def read_bytes(self, path: Path) -> bytes:
        content = self._contents.get(path)
        return content if content is not None else super().read_bytes(path)
