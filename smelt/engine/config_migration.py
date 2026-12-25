from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.context import AnalysisContext
from smelt.config import ConfigError, load_config
from smelt.config.locations import config_files, raw_config
from smelt.rules.registry import build_rule_set

from .debt_migration import empty_debt
from .layer_migration import MigrateLayerModules
from .migrated_files import MigratedFile, preview, shown_path
from .migration import (
    RuleEnablement,
    binding_policy,
    enable_rules,
    migrate_policy,
    project_limit_rules,
)
from .rules.renaming import rename_rules
from .rules.settings import RuleSettings

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from smelt.config import LoadedConfig


_LEGACY_LAYOUT = 3


def migrated_config(path: Path, *, enable_policies: bool) -> dict[Path, MigratedFile]:
    files = _migrated_files(path)
    loaded = load_config(path, store=preview(files))
    rules = build_rule_set(loaded, lazy=True)
    settings = RuleSettings(rules, loaded, validate=False)
    root = files.get(loaded.path) or files.setdefault(
        loaded.path, MigratedFile(loaded.path)
    )
    enablements: list[RuleEnablement] = []
    for rule, locations in settings.policy_enablements() if enable_policies else ():
        enablements.extend(
            RuleEnablement(location, rule.name) for location in locations
        )
    root.apply(enable_rules(root.after, enablements))
    return files | empty_debt(loaded)


def load_for_review(path: Path) -> LoadedConfig:
    return load_config(path, store=preview(_migrated_files(path, review=True)))


def renamed_config(path: Path) -> dict[Path, MigratedFile]:
    inputs = config_files(path)
    files = {
        source: MigratedFile(source) for source in (*inputs.project, *inputs.members)
    }
    for source, file in files.items():
        try:
            renamed = rename_rules(file.after)
        except ConfigError as exc:
            raise ConfigError(
                exc.issues, shown_path(source, inputs.project[-1].parent)
            ) from exc
        if renamed.notes:
            file.apply(renamed)
            file.update_schema()
    return files


def validate_migration(path: Path, files: Mapping[Path, MigratedFile]) -> None:
    store = preview(files)
    loaded = load_config(path, store=store)
    policy = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
    policy.validate_packages(AnalysisContext(loaded.root, loaded.config, store=store))


def convert_bindings(path: Path, files: dict[Path, MigratedFile]) -> None:
    store = preview(files)
    inputs = config_files(path, store=store)
    project = raw_config(inputs.project[-1], store=store)
    for source, file in files.items():
        raw = raw_config(source, store=store) if source in inputs.members else project
        legacy_path = None
        if raw.get("version", project.get("version")) == _LEGACY_LAYOUT:
            arch = raw.get("architecture")
            legacy_path = (
                "feature_path"
                if isinstance(arch, dict) and arch.get("features") is not None
                else "root_path"
            )
        try:
            file.apply(binding_policy(file.after, legacy_path=legacy_path))
            file.update_schema()
        except ConfigError as exc:
            raise ConfigError(exc.issues, shown_path(source, path.parent)) from exc


def _migrated_files(path: Path, *, review: bool = False) -> dict[Path, MigratedFile]:
    inputs = config_files(path)
    files = {
        source: MigratedFile(source) for source in (*inputs.project, *inputs.members)
    }
    project_limits = project_limit_rules(
        files[source].before for source in inputs.project
    )
    bases = set(inputs.project[:-1])
    inherited_rules: frozenset[str] = frozenset()
    original = preview(files)
    migrate_project_layers = MigrateLayerModules()
    for source, file in files.items():
        migrate_layers = (
            migrate_project_layers
            if source in inputs.project
            else MigrateLayerModules()
        )
        try:
            file.apply(
                migrate_layers(
                    file.before,
                    raw_config(source, store=original),
                    final=source not in bases,
                )
            )
            migration = migrate_policy(
                file.after,
                review=review,
                inherited_rules=inherited_rules,
                project_limits=project_limits if source in bases else frozenset(),
            )
        except ConfigError as exc:
            raise ConfigError(
                exc.issues, shown_path(source, inputs.project[-1].parent)
            ) from exc
        file.apply(migration)
        file.update_schema()
        if source in inputs.project:
            inherited_rules = migration.configured_rules
    convert_bindings(inputs.project[-1], files)
    return files
