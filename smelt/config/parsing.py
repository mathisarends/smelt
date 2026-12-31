from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from pydantic import TypeAdapter, ValidationError

from .base_versions import CURRENT_VERSION
from .discovery import packages_in
from .errors import ConfigError, ConfigIssue
from .models import RuleSetting, SmeltConfig
from .policy_format import expand_policy
from .rule_options import compile_rules, rule_error
from .validation import partial_layer_issues, validate_semantics
from .validation_issues import issues_from_validation
from .workspace import expand_workspace

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from .documents import JsonObject
    from .source import SourceStore

OUTDATED_VERSION = (
    "versions 1 through 4 are no longer read; use Smelt 0.40.0 and run `smelt config migrate --write` "
    "to convert this file to version 5"
)


def parse_config(
    raw: object,
    *,
    source: str | None = None,
    root: Path | None = None,
    store: SourceStore | None = None,
    composed: bool = False,
) -> tuple[SmeltConfig, tuple[ConfigIssue, ...]]:
    data = _supported_mapping(raw, source)
    direct = not composed and data["version"] == CURRENT_VERSION
    if direct:
        data = compile_rules(data, source=source)
    try:
        return _parse(data, source=source, root=root, store=store)
    except ConfigError as exc:
        if direct:
            raise rule_error(exc) from exc
        raise


def parse_rule_layers(
    layers: Iterable[Mapping[str, object]], sources: Iterable[str]
) -> list[dict[str, RuleSetting]]:
    adapter = TypeAdapter(dict[str, RuleSetting])
    parsed = []
    for raw, source in zip(layers, sources, strict=True):
        try:
            parsed.append(adapter.validate_python(raw))
        except ValidationError as exc:
            issues = issues_from_validation(exc, prefix=("rules",))
            raise ConfigError(issues, source) from exc
    return parsed


def _parse(
    data: JsonObject,
    *,
    source: str | None,
    root: Path | None,
    store: SourceStore | None,
) -> tuple[SmeltConfig, tuple[ConfigIssue, ...]]:
    config = _validated(data, source)
    if config.members and config.project.workspace is None:
        raise ConfigError(
            [ConfigIssue("members", "member configs require project.workspace: uv")],
            source,
        )
    if config.project.workspace is not None and root is not None:
        try:
            config = expand_workspace(config, root, store=store)
        except ConfigError as exc:
            raise ConfigError(exc.issues, source) from exc
    config = _with_root_packages(config, root, source, store=store)
    errors, diagnostics = validate_semantics(config)
    if errors:
        raise ConfigError(errors, source)
    return config, tuple(diagnostics)


def _supported_mapping(raw: object, source: str | None) -> JsonObject:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError([ConfigIssue("", "the top level must be a mapping")], source)
    if "version" not in raw:
        raise ConfigError([ConfigIssue("version", "`version: 6` is required")], source)
    if outdated := _outdated_versions(raw):
        raise ConfigError(outdated, source)
    return raw


def _validated(raw: JsonObject, source: str | None) -> SmeltConfig:
    expanded = expand_policy(raw, source)
    try:
        return SmeltConfig.model_validate(expanded)
    except ValidationError as exc:
        issues = issues_from_validation(exc)
        reported = {issue.path for issue in issues}
        for issue in partial_layer_issues(expanded):
            if issue.path not in reported:
                issues.append(replace(issue, semantic=True))
                reported.add(issue.path)
        raise ConfigError(issues, source) from exc


def _outdated_versions(raw: Mapping[str, object]) -> list[ConfigIssue]:
    members = raw.get("members")
    files = [("", raw)] + (
        [
            (f"members.{name}.", member)
            for name, member in members.items()
            if isinstance(member, dict)
        ]
        if isinstance(members, dict)
        else []
    )
    return [
        ConfigIssue(f"{prefix}version", OUTDATED_VERSION)
        for prefix, file in files
        if file.get("version") in (1, 2, 3, 4)
    ]


def _with_root_packages(
    config: SmeltConfig,
    root: Path | None,
    source: str | None,
    *,
    store: SourceStore | None = None,
) -> SmeltConfig:
    project = config.project
    if project.root_packages:
        return config
    found: dict[str, None] = {}
    if root is not None:
        for source_root in project.source_roots:
            packages = packages_in(root / source_root, store=store)
            found.update(dict.fromkeys(package.name for package in packages))
    if not found:
        where = ", ".join(project.source_roots)
        raise ConfigError(
            [
                ConfigIssue(
                    "project.root_packages",
                    f"no packages found under source_roots ({where}); "
                    "set root_packages or source_roots",
                )
            ],
            source,
        )
    return config.model_copy(
        update={"project": project.model_copy(update={"root_packages": tuple(found)})}
    )
