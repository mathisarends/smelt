from __future__ import annotations

import re
import types
from collections.abc import Hashable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import TypeAdapter, ValidationError

from smelt.config.base_versions import collapse_installed, version_issues
from smelt.config.composition import ConfigComposition, add_member, compose_config
from smelt.config.discovery import packages_in
from smelt.config.errors import (
    ConfigError,
    ConfigIssue,
)
from smelt.config.models import RuleSetting, SmeltConfig
from smelt.config.project_rules import Rule, load_project_rules
from smelt.config.source import SourceStore
from smelt.config.validation import partial_layer_issues, validate_semantics
from smelt.config.validation_issues import issues_from_validation
from smelt.config.workspace import (
    expand_workspace,
    member_config_files,
    member_directories,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

CONFIG_FILENAME = "smelt.yml"
CONFIG_FILENAMES = (CONFIG_FILENAME, "smelt.yaml")


class _StrictBoolLoader(yaml.SafeLoader):
    """YAML 1.2 booleans: only ``true``/``false``, so ``off`` stays a string."""

    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[Any, Any]:
        if isinstance(node, yaml.MappingNode):
            keys: dict[Hashable, yaml.Node] = {}
            for key_node, _ in node.value:
                if key_node.tag == "tag:yaml.org,2002:merge":
                    continue  # Explicit keys may override inherited YAML defaults.
                key = self.construct_object(key_node, deep=deep)
                if not isinstance(key, Hashable):
                    continue  # The standard constructor diagnoses invalid keys.
                if key in keys:
                    raise yaml.constructor.ConstructorError(
                        "first definition of key",
                        keys[key].start_mark,
                        f"duplicate key {key!r}",
                        key_node.start_mark,
                    )
                keys[key] = key_node
        return super().construct_mapping(node, deep=deep)


_StrictBoolLoader.yaml_implicit_resolvers = {
    key: [(tag, regex) for tag, regex in resolvers if tag != "tag:yaml.org,2002:bool"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_StrictBoolLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
    list("tTfF"),
)


def _load_yaml(text: str) -> object:
    return yaml.load(text, Loader=_StrictBoolLoader)  # noqa: S506 -- _StrictBoolLoader inherits SafeLoader and adjusts boolean resolution.


@dataclass(frozen=True, slots=True)
class LoadedConfig:
    config: SmeltConfig
    path: Path
    warnings: tuple[ConfigIssue, ...] = ()
    source: SourceStore | None = None
    inputs: tuple[Path, ...] = ()
    # The file that declares each key, by the key's location.
    origins: Mapping[str, str] = field(
        default_factory=lambda: types.MappingProxyType({})
    )
    member: str | None = None  # the workspace member whose config was selected
    rule_sources: tuple[str, ...] = ()
    project_rules: tuple[Rule, ...] = ()
    # The pkg: name of each base read from an installed package, by its path.
    package_labels: Mapping[str, str] = field(
        default_factory=lambda: types.MappingProxyType({})
    )

    @property
    def root(self) -> Path:
        """Project root: the directory containing the config file."""
        return self.path.parent

    def explain_error(self, error: ConfigError) -> ConfigError:
        """Attribute effective-policy errors to the file declaring each value."""
        if len(self.inputs) <= 1:
            return error.relative_to(self.root)
        return _with_origins(
            error,
            ConfigComposition(
                raw={"members": self.config.members}, origins=dict(self.origins)
            ),
            self.package_labels,
        ).relative_to(self.root)

    def display_source(self, source: str | None) -> str:
        """A config file as a reader writes it: relative to the project, or as the
        ``pkg:<package>/<file>`` reference of an installed base."""
        if source is None:
            return self.path.name
        if (label := self.package_labels.get(Path(source).as_posix())) is not None:
            return label
        path = Path(source)
        if not path.is_absolute():
            return path.as_posix()
        return (
            path.relative_to(self.root).as_posix()
            if path.is_relative_to(self.root)
            else path.as_posix()
        )

    def source_for(self, location: str) -> str | None:
        """The nearest explicitly declared key's file."""
        composition = ConfigComposition(origins=dict(self.origins))
        return composition.source_for(location)


def discover_config(start: Path, *, store: SourceStore | None = None) -> Path | None:
    """Walk up from ``start`` looking for ``smelt.yml`` or ``smelt.yaml``."""
    store = store if store is not None else SourceStore()
    current = store.resolve(start)
    for directory in (current, *current.parents):
        for filename in CONFIG_FILENAMES:
            candidate = directory / filename
            if store.is_file(candidate):
                return candidate
    return None


def load_config(path: Path, *, store: SourceStore | None = None) -> LoadedConfig:
    """Load a project config; a workspace member's config selects its root."""
    view = store if store is not None else SourceStore()
    path = view.resolve(path)
    member: str | None = None
    try:
        if (workspace := _workspace_of(path, view)) is not None:
            path, member = workspace
        return _load_selected(path, view, member=member, store=store)
    except ConfigError as exc:
        shown = exc.relative_to(path.parent)
        if shown is exc:
            raise
        raise shown from exc


@dataclass(frozen=True, slots=True)
class ConfigFiles:
    project: tuple[Path, ...]
    members: tuple[Path, ...]


def config_files(path: Path, *, store: SourceStore | None = None) -> ConfigFiles:
    """Configuration files in inheritance order: bases, root, then workspace members.

    Only the YAML is read, so a version 1 workspace can be migrated as a whole.
    Bases of installed packages are left out: their package owns them.
    """
    view = store if store is not None else SourceStore()
    path = view.resolve(path)
    if (workspace := _workspace_of(path, view)) is not None:
        path = workspace[0]
    composed = compose_config(path, view, _load_yaml)
    project = tuple(
        file for file in dict.fromkeys(composed.files) if file not in composed.installed
    )
    members = (
        member_config_files(path.parent, store=view).values()
        if _declares_workspace(composed.raw)
        else ()
    )
    return ConfigFiles(project, tuple(file for file in members if file not in project))


def parse_config(
    raw: object,
    *,
    source: str | None = None,
    root: Path | None = None,
    store: SourceStore | None = None,
) -> tuple[SmeltConfig, tuple[ConfigIssue, ...]]:
    """Validate a raw config; ``root`` lets omitted root_packages be discovered."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError([ConfigIssue("", "the top level must be a mapping")], source)
    if "version" not in raw:
        raise ConfigError([ConfigIssue("version", "`version: 3` is required")], source)
    if outdated := _outdated_versions(raw):
        raise ConfigError(outdated, source)
    try:
        config = SmeltConfig.model_validate(raw)
    except ValidationError as exc:
        issues = issues_from_validation(exc)
        reported = {issue.path for issue in issues}
        for issue in partial_layer_issues(raw):
            if issue.path not in reported:
                issues.append(replace(issue, semantic=True))
                reported.add(issue.path)
        raise ConfigError(issues, source) from exc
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
    errors, warnings = validate_semantics(config)
    if errors:
        raise ConfigError(errors, source)
    return config, tuple(warnings)


def raw_config(path: Path, *, store: SourceStore | None = None) -> Mapping[str, object]:
    """The composed YAML before validation; empty when it cannot be read."""
    try:
        raw = compose_config(
            path, store if store is not None else SourceStore(), _load_yaml
        ).raw
    except ConfigError:
        return {}
    return raw if isinstance(raw, dict) else {}


def _outdated_versions(raw: Mapping[str, object]) -> list[ConfigIssue]:
    """Only the migration tool accepts earlier versions."""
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
        ConfigIssue(f"{prefix}version", _OUTDATED_VERSION)
        for prefix, file in files
        if file.get("version") in (1, 2)
    ]


_OUTDATED_VERSION = (
    "versions 1 and 2 are no longer read; run `smelt config migrate --write` "
    "to convert this file to version 3"
)


def _load_selected(
    path: Path, view: SourceStore, *, member: str | None, store: SourceStore | None
) -> LoadedConfig:
    composed = compose_config(path, view, _load_yaml)
    labels = composed.labels()
    if issues := version_issues(composed.versions, labels, path):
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
    if _declares_workspace(composed.raw):
        members = member_config_files(path.parent, store=view)
        for name, file in members.items():
            add_member(composed, name, file, store=view, parse_yaml=_load_yaml)
        misplaced = _misplaced_configs(path, view, known=set(composed.files))
    try:
        config, warnings = parse_config(
            composed.raw, source=path.name, root=path.parent, store=store
        )
    except ConfigError as exc:
        if composed.composite:
            raise _with_origins(exc, composed, labels) from exc
        raise
    if len(composed.rule_layers) > 1:
        adapter = TypeAdapter(dict[str, RuleSetting])
        layers = []
        for raw, source in zip(
            composed.rule_layers, composed.rule_sources, strict=True
        ):
            try:
                layers.append(adapter.validate_python(raw))
            except ValidationError as exc:
                issues = issues_from_validation(exc, prefix=("rules",))
                raise ConfigError(issues, source) from exc
        config = config.with_rule_layers(layers)
    if composed.composite:
        warnings = tuple(
            ConfigIssue(issue.path, issue.message, composed.source_for(issue.path))
            for issue in warnings
        )
    plugin_owner = Path(composed.source_for("plugins") or path)
    return LoadedConfig(
        project_rules=load_project_rules(
            config.plugins, plugin_owner, root=path.parent, store=view
        ),
        config=config,
        path=path,
        warnings=(*warnings, *misplaced),
        source=store,
        inputs=tuple(composed.files),
        origins=types.MappingProxyType(composed.origins),
        member=member,
        rule_sources=tuple(composed.rule_sources),
        package_labels=types.MappingProxyType(labels),
    )


def _workspace_of(path: Path, store: SourceStore) -> tuple[Path, str | None] | None:
    """Find the enclosing workspace even when a nested policy is misplaced."""
    if path.name not in CONFIG_FILENAMES:
        return None
    directory = path.parent
    for parent in directory.parents:
        candidate = next(
            (
                parent / name
                for name in CONFIG_FILENAMES
                if store.is_file(parent / name)
            ),
            None,
        )
        if candidate is None:
            continue
        try:
            composed = compose_config(candidate, store, _load_yaml)
        except ConfigError as exc:
            raise exc.relative_to(candidate.parent) from exc
        members = [
            entry.path
            for entry in member_directories(parent, store=store)
            if entry.skipped is None
        ]
        relative = directory.relative_to(parent).as_posix()
        if _declares_workspace(composed.raw):
            owners = [
                name
                for name in members
                if relative == name or relative.startswith(name + "/")
            ]
            return candidate, max(owners, key=len, default=None)
        if (
            relative in members
            and "version" not in compose_config(path, store, _load_yaml).raw
        ):
            raise ConfigError(
                [
                    ConfigIssue(
                        "project.workspace",
                        "this looks like a member config; set project.workspace: uv in the workspace root",
                    )
                ],
                candidate.as_posix(),
            )
        if relative not in members:
            continue
        return None
    return None


def _misplaced_configs(
    root_file: Path, store: SourceStore, *, known: set[Path]
) -> tuple[ConfigIssue, ...]:
    root = root_file.parent
    return tuple(
        ConfigIssue(
            "",
            "ignored config; workspace policy belongs at the root or in a declared member directory",
            candidate.relative_to(root).as_posix(),
        )
        for candidate in sorted(_workspace_config_paths(root, store))
        if candidate not in known
    )


def _workspace_config_paths(root: Path, store: SourceStore) -> Iterator[Path]:
    inventory = store.yaml_inventory(root)
    skip = {"venv", "env", "node_modules", "build", "dist", "__pycache__"}
    if inventory is not None:
        for relative in inventory:
            candidate = root / relative
            if candidate.name in CONFIG_FILENAMES and not any(
                part.startswith(".") or part in skip
                for part in relative.split("/")[:-1]
            ):
                yield candidate
        return
    pending = [root]
    while pending:
        directory = pending.pop()
        for entry in store.iterdir(directory):
            if entry.name in CONFIG_FILENAMES and store.is_file(entry):
                yield entry
            elif (
                not entry.name.startswith(".")
                and entry.name not in skip
                and store.is_dir(entry)
                and store.resolve(entry) == entry
            ):
                pending.append(entry)


def _declares_workspace(raw: dict[str, Any]) -> bool:
    project = raw.get("project")
    return isinstance(project, dict) and project.get("workspace") == "uv"


def _with_origins(
    error: ConfigError, composed: ConfigComposition, labels: Mapping[str, str]
) -> ConfigError:
    issues = [
        replace(
            issue,
            path=_member_relative(issue.path, composed),
            source=composed.source_for(issue.path),
        )
        for issue in error.issues
    ]
    return ConfigError(collapse_installed(issues, labels), error.source)


def _member_relative(location: str, composed: ConfigComposition) -> str:
    """Name a member's key as written in its own file: ``rules.x``, not ``members.m.rules.x``."""
    prefixes = (f"members.{member}." for member in composed.raw.get("members", {}))
    matching_prefix = max(
        (prefix for prefix in prefixes if location.startswith(prefix)),
        key=len,
        default="",
    )
    return location.removeprefix(matching_prefix)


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
    found = (
        list(
            dict.fromkeys(
                package.name
                for source_root in project.source_roots
                for package in packages_in(root / source_root, store=store)
            )
        )
        if root is not None
        else []
    )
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
        update={"project": project.model_copy(update={"root_packages": found})}
    )
