from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from .errors import ConfigError, ConfigIssue

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from .source import SourceStore


class ExtensionSource(NamedTuple):
    path: str
    text: str


def extension_files(
    path: Path, patterns: Sequence[str], view: SourceStore
) -> dict[Path, str]:
    root = path.parent
    files: dict[Path, str] = {}
    for pattern in patterns:
        if not _valid_pattern(pattern):
            raise ConfigError(
                [
                    ConfigIssue(
                        "extensions",
                        f"expected .smelt/path.py or .smelt/directory/*.py, got {pattern}",
                    )
                ],
                path.name,
            )
        matches = sorted(
            file for file in view.glob(root, pattern) if view.is_file(file)
        )
        if not matches:
            raise ConfigError(
                [ConfigIssue("extensions", f"no rule files matched {pattern}")],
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
    if not pattern.startswith(".smelt/") or not pattern.endswith(".py"):
        return False
    path = pattern.removesuffix("*.py")
    if any(char in path for char in "*?[\\:"):
        return False
    if any(part in ("", ".", "..") for part in pattern.split("/")):
        return False
    return path == pattern or path.endswith("/")
