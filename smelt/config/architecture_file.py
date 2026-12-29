from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from . import native
from .errors import ConfigError, ConfigIssue

if TYPE_CHECKING:
    from pathlib import Path

    from .documents import JsonObject
    from .source import SourceStore

REFERENCE_PATTERN = (
    r"^(?!/)(?!.*//)(?!.*(?:^|/)\.\.(?:/|$))[^:\\\x00-\x1f\x7f-\x9f]*\.smelt$"
)


@dataclass(frozen=True, slots=True)
class FeatureDependency:
    name: str
    line: int
    targets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ArchitectureReference:
    path: Path
    fields: frozenset[str]
    dependencies: tuple[FeatureDependency, ...]

    def declares(self, field: str, *, scope: str) -> bool:
        prefix = scope + "."
        name = field.removeprefix(prefix).partition(".")[0].partition("[")[0]
        return field.startswith(prefix) and name in self.fields


def expand_reference(
    raw: JsonObject, owner: Path, *, store: SourceStore
) -> ArchitectureReference | None:
    value = raw.get("architecture")
    match value:
        case dict() if "file" in value:
            inline = value.copy()
            name = inline.pop("file")
        case str() as name:
            inline = {}
        case _:
            return None
    if not isinstance(name, str) or not re.fullmatch(REFERENCE_PATTERN, name):
        raise _invalid_path(owner)
    path = store.resolve(owner.parent / name)
    if not path.is_relative_to(store.resolve(owner.parent)):
        raise _invalid_path(owner)
    try:
        text = store.read_text(path)
    except (OSError, UnicodeError) as exc:
        issue = ConfigIssue("architecture", f"cannot read {path.as_posix()}: {exc}")
        raise ConfigError([issue], owner.as_posix()) from exc
    layout, dependencies = _parse_architecture(
        text, source=path.as_posix(), inline=list(inline)
    )
    raw["architecture"] = layout | inline
    return ArchitectureReference(path, frozenset(layout), dependencies)


def _parse_architecture(
    text: str, *, source: str, inline: list[str]
) -> tuple[JsonObject, tuple[FeatureDependency, ...]]:
    try:
        result = native.request(
            "--internal-architecture", {"text": text, "inline": inline}
        )
    except (OSError, native.NativeError) as exc:
        raise ConfigError([ConfigIssue("architecture", str(exc))], source) from exc
    architecture = result.get("architecture")
    if not isinstance(architecture, dict):
        error = result.get("error", "the native core returned no architecture")
        raise ConfigError([ConfigIssue("", f"{source}:{error}")], source)
    dependencies = TypeAdapter(tuple[FeatureDependency, ...])
    return architecture, dependencies.validate_python(result["dependencies"])


def _invalid_path(owner: Path) -> ConfigError:
    message = (
        "expected a mapping or a local relative .smelt path inside the policy directory"
    )
    return ConfigError([ConfigIssue("architecture", message)], owner.as_posix())
