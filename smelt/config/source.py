from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .strict_yaml import load_yaml

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path


_LEGACY_HEADER = re.compile(
    r"^# Smelt Policy (\S+)\. `smelt policy sync` writes this file\."
)


_STYLE_HEADER = re.compile(
    r"^# Smelt House Style (\S+)\. `smelt style sync` writes this file\."
)


def legacy_policy_version(text: str) -> str | None:
    header = _LEGACY_HEADER.match(text)
    return header[1] if header else None


def style_version(text: str) -> str | None:
    header = _STYLE_HEADER.match(text)
    return header[1] if header else None


class SourceStore:
    def resolve(self, path: Path) -> Path:
        return path.resolve()

    def is_file(self, path: Path) -> bool:
        return path.is_file()

    def is_dir(self, path: Path) -> bool:
        return path.is_dir()

    def exists(self, path: Path) -> bool:
        return path.exists()

    def iterdir(self, path: Path) -> Iterator[Path]:
        yield from path.iterdir()

    def glob(self, path: Path, pattern: str) -> Iterator[Path]:
        yield from path.glob(pattern)

    def read_yaml(self, path: Path) -> object:
        return load_yaml(self.read_text(path))

    def read_text(self, path: Path, *, encoding: str = "utf-8") -> str:
        return (
            self.read_bytes(path)
            .decode(encoding)
            .replace("\r\n", "\n")
            .replace("\r", "\n")
        )

    def read_bytes(self, path: Path) -> bytes:
        return path.read_bytes()

    def identity(self, path: Path) -> str | None:  # noqa: ARG002 -- Stores with a snapshot use the path.
        return None

    def prefetch(self, paths: Iterable[Path]) -> None:
        pass

    def inventory(self) -> Iterable[Path] | None:
        return None

    def yaml_inventory(self, root: Path) -> Iterable[str] | None:  # noqa: ARG002 -- Stores with a snapshot use the root.
        return None
