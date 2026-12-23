from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from smelt.config import ConfigError, load_config
from smelt.config.locations import config_files, raw_config
from smelt.config.source import SourceStore
from smelt.rules.registry import build_rule_set

from .debt_migration import empty_debt
from .layer_migration import MigrateLayerModules
from .migrated_files import (
    InstalledBases,
    MigratedConfig,
    MigratedFile,
    preview,
    shown_path,
)
from .migration import (
    RuleEnablement,
    enable_rules,
    migrate_policy,
    project_limit_rules,
)
from .rules.renaming import rename_rules
from .rules.settings import RuleSettings

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig


def renamed_config(path: Path) -> MigratedConfig:
    return MigratedConfig(_renamed_files(path), InstalledBases(rename_rules))


def migrated_config(path: Path, *, enable_policies: bool) -> MigratedConfig:
    files = _migrated_files(path)
    bases = InstalledBases(migrate_policy)
    loaded = load_config(path, store=preview(files, bases))
    rules = build_rule_set(loaded, lazy=True)
    settings = RuleSettings(rules, loaded, validate=False)
    root = files.get(loaded.path) or files.setdefault(
        loaded.path, MigratedFile(loaded.path)
    )
    enablements: list[RuleEnablement] = []
    for rule, locations in settings.policy_enablements() if enable_policies else ():
        enablements.extend(
            RuleEnablement(
                location, rule.name, settings.migration_severity(rule, location)
            )
            for location in locations
        )
    root.apply(enable_rules(root.after, enablements))
    return MigratedConfig(files | empty_debt(loaded), bases)


def load_for_review(path: Path) -> LoadedConfig:
    files = _migrated_files(path, review=True)
    bases = InstalledBases(partial(migrate_policy, review=True))
    return load_config(path, store=preview(files, bases))


def _renamed_files(path: Path) -> dict[Path, MigratedFile]:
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
    disk = SourceStore()
    original = preview(files, disk)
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
    return files
