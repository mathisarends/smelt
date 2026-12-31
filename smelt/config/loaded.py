from __future__ import annotations

import types
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from .base_versions import CURRENT_VERSION
from .composition import ConfigComposition
from .errors import ConfigError
from .rule_options import rule_error, rule_path

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .errors import ConfigIssue
    from .extended_lists import ExtendedList
    from .extensions import ExtensionSource
    from .models import SmeltConfig
    from .replaced_lists import DroppedEntries
    from .source import SourceStore


@dataclass(frozen=True, slots=True)
class LoadedConfig:
    config: SmeltConfig
    path: Path
    diagnostics: tuple[ConfigIssue, ...] = ()
    source: SourceStore | None = None
    inputs: tuple[Path, ...] = ()
    extensions: tuple[ExtensionSource, ...] = ()
    origins: Mapping[str, str] = field(
        default_factory=lambda: types.MappingProxyType({})
    )
    member: str | None = None
    rule_sources: tuple[str, ...] = ()
    dropped: tuple[DroppedEntries, ...] = ()
    extended: tuple[ExtendedList, ...] = ()

    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def uses_rule_options(self) -> bool:
        return self.config.version == CURRENT_VERSION

    def option_path(self, location: str) -> str:
        return rule_path(location) if self.uses_rule_options else location

    def explain_error(self, error: ConfigError) -> ConfigError:
        if len(self.inputs) > 1:
            error = with_origins(
                error,
                ConfigComposition(
                    raw={"members": self.config.members}, origins=self.origins
                ),
            )
        if self.uses_rule_options:
            error = rule_error(error)
        return error.relative_to(self.root)

    def display_source(self, source: str | None) -> str:
        if source is None:
            return self.path.name
        path = Path(source)
        if not path.is_absolute():
            return path.as_posix()
        return (
            path.relative_to(self.root).as_posix()
            if path.is_relative_to(self.root)
            else path.as_posix()
        )

    def dropped_entries(self) -> tuple[DroppedEntries, ...]:
        return tuple(
            replace(
                item,
                key=self.option_path(item.key),
                file=self.display_source(item.file),
                base=self.display_source(item.base),
            )
            for item in self.dropped
        )

    def extended_lists(self) -> tuple[ExtendedList, ...]:
        return tuple(
            replace(item.displayed(self.display_source), key=self.option_path(item.key))
            for item in self.extended
        )

    def source_for(self, location: str) -> str | None:
        composition = ConfigComposition(origins=self.origins)
        return composition.source_for(location)


def with_origins(error: ConfigError, composed: ConfigComposition) -> ConfigError:
    issues = [
        replace(
            issue,
            path=_member_relative(issue.path, composed),
            source=composed.source_for(issue.path),
        )
        for issue in error.issues
    ]
    return ConfigError(issues, error.source)


def _member_relative(location: str, composed: ConfigComposition) -> str:
    prefixes = (f"members.{member}." for member in composed.raw.get("members", {}))
    matching_prefix = max(
        (prefix for prefix in prefixes if location.startswith(prefix)),
        key=len,
        default="",
    )
    return location.removeprefix(matching_prefix)
