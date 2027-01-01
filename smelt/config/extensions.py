from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from .errors import ConfigError, ConfigIssue

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from .source import SourceStore


_UNSUPPORTED = "Smelt no longer ships this pack"
REMOVED_PACK_SOURCES = {
    "package:smelt-cli/dishka": "the Dishka rules are built in",
    "package:smelt-cli/fastapi": _UNSUPPORTED,
    "package:smelt-cli/fastapi-canon": _UNSUPPORTED,
}


class ExtensionSource(NamedTuple):
    path: str
    text: str


def extension_files(
    path: Path, patterns: Sequence[str], view: SourceStore
) -> dict[Path, str]:
    root = path.parent
    files: dict[Path, str] = {}
    for spec in patterns:
        package = pack_source(spec)
        pattern = package.path if package else spec
        if not _valid_pattern(pattern):
            raise ConfigError(
                [
                    ConfigIssue(
                        "extensions",
                        f"expected .smelt/path.py or .smelt/directory/*.py, a .smelt/ JSON file or a package source, got {pattern}",
                    )
                ],
                path.name,
            )
        matches = sorted(
            file for file in view.glob(root, pattern) if view.is_file(file)
        )
        if not matches:
            raise ConfigError(
                [
                    ConfigIssue(
                        "extensions",
                        f"no rule files matched {pattern}"
                        + ("; run smelt extensions sync" if package else ""),
                    )
                ],
                path.name,
            )
        for file in matches:
            name = file.relative_to(root).as_posix()
            if not view.resolve(file).is_relative_to(root):
                raise ConfigError(
                    [ConfigIssue("extensions", f"{name} resolves outside the project")],
                    path.name,
                )
            if file in files:
                raise ConfigError(
                    [ConfigIssue("extensions", f"duplicate extension {name}")],
                    path.name,
                )
            try:
                files[file] = view.read_text(file)
            except (OSError, UnicodeError) as exc:
                raise ConfigError(
                    [ConfigIssue("extensions", f"{name}: {exc}")], path.name
                ) from exc
    return files


def _valid_pattern(pattern: str) -> bool:
    if not pattern.startswith(".smelt/") or not pattern.endswith((".py", ".json")):
        return False
    path = pattern.removesuffix("*.py")
    if any(char in path for char in "*?[\\:"):
        return False
    if any(part in ("", ".", "..") for part in pattern.split("/")):
        return False
    return path == pattern or path.endswith("/")


class PackSource(NamedTuple):
    distribution: str
    name: str

    @property
    def path(self) -> str:
        return f".smelt/extensions/{self.name}.json"


def pack_source(pattern: str) -> PackSource | None:
    match = re.fullmatch(
        r"package:([a-z][a-z0-9]*(?:-[a-z0-9]+)*)(?:/([a-z][a-z0-9]*(?:-[a-z0-9]+)*))?",
        pattern,
    )
    if not match:
        return None
    distribution, name = match.groups()
    return PackSource(distribution, name or distribution)
