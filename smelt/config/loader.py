from __future__ import annotations

import types
from typing import TYPE_CHECKING

from .base_versions import CURRENT_VERSION, version_issues
from .composition import add_member, compose_config
from .errors import ConfigError, ConfigIssue
from .extensions import ExtensionSource, extension_files
from .loaded import LoadedConfig, with_origins
from .locations import declares_workspace, misplaced_configs, workspace_of
from .parsing import parse_config, parse_rule_layers
from .rule_options import rule_error, rule_path
from .source import SourceStore
from .workspace import member_config_files

if TYPE_CHECKING:
    from pathlib import Path


def load_config(path: Path, *, store: SourceStore | None = None) -> LoadedConfig:
    view = store if store is not None else SourceStore()
    path = view.resolve(path)
    member: str | None = None
    try:
        if (workspace := workspace_of(path, view)) is not None:
            path, member = workspace
        return _load_selected(path, view, member=member, store=store)
    except ConfigError as exc:
        shown = exc.relative_to(path.parent)
        if shown is exc:
            raise
        raise shown from exc


def _load_selected(
    path: Path, view: SourceStore, *, member: str | None, store: SourceStore | None
) -> LoadedConfig:
    composed = compose_config(path, view)
    if issues := version_issues(composed.versions, path):
        raise ConfigError(issues, path.name)
    if "members" in composed.raw:
        raise ConfigError(
            [
                ConfigIssue(
                    "members",
                    "not a config key; each workspace member keeps its own smelt.yml",
                )
            ],
            composed.source_for("members") or path.name,
        )
    misplaced: tuple[ConfigIssue, ...] = ()
    if declares_workspace(composed.raw):
        members = member_config_files(path.parent, store=view)
        for name, file in members.items():
            add_member(composed, name, file, store=view)
        misplaced = misplaced_configs(path, view, known=set(composed.files))
    try:
        config, diagnostics = parse_config(
            composed.raw, source=path.name, root=path.parent, store=store, composed=True
        )
    except ConfigError as exc:
        error = with_origins(exc, composed) if composed.composite else exc
        if composed.raw.get("version") == CURRENT_VERSION:
            raise rule_error(error) from exc
        if error is exc:
            raise
        raise error from exc
    if len(composed.rule_layers) > 1:
        layers = parse_rule_layers(composed.rule_layers, composed.rule_sources)
        config = config.with_rule_layers(layers)
    if composed.composite or config.version == CURRENT_VERSION:
        diagnostics = tuple(
            ConfigIssue(
                rule_path(issue.path)
                if config.version == CURRENT_VERSION
                else issue.path,
                issue.message,
                composed.source_for(issue.path) if composed.composite else issue.source,
            )
            for issue in diagnostics
        )
    extensions = extension_files(path, config.extensions, view)
    return LoadedConfig(
        config=config,
        path=path,
        diagnostics=(*diagnostics, *misplaced),
        source=store,
        inputs=(*composed.files, *extensions),
        extensions=tuple(
            ExtensionSource(file.relative_to(path.parent).as_posix(), text)
            for file, text in extensions.items()
        ),
        origins=types.MappingProxyType(composed.origins),
        member=member,
        rule_sources=tuple(composed.rule_sources),
        dropped=composed.dropped,
        extended=composed.extended_lists(),
    )
