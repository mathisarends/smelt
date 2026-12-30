from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.context import AnalysisContext
from smelt.config import ConfigError, load_config
from smelt.config.locations import config_files
from smelt.rules.registry import build_rule_set

from .architecture_migration import migrate_architectures
from .exclusion_migration import migrate_exclusions
from .migrated_files import MigratedFile, preview, shown_path
from .migration import migrate_policy
from .placement_changes import placement_changes
from .rules.renaming import rename_rules
from .rules.settings import RuleSettings

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


def migrated_config(path: Path) -> dict[Path, MigratedFile]:
    inputs = config_files(path)
    files = {
        source: MigratedFile(source) for source in (*inputs.project, *inputs.members)
    }
    inherited_layers: set[str] = set()
    for source, file in files.items():
        layers = inherited_layers if source in inputs.project else None
        try:
            file.apply(migrate_policy(file.after, inherited_layers=layers))
            renamed = rename_rules(file.after)
        except ConfigError as exc:
            raise ConfigError(
                exc.issues, shown_path(source, inputs.project[-1].parent)
            ) from exc
        file.apply(renamed)
    project = [files[source] for source in inputs.project]
    members = [files[source] for source in inputs.members]
    migrate_architectures(project, members)
    migrate_exclusions(project)
    for file in files.values():
        file.update_schema()
    return files


def review_migration(path: Path, files: Mapping[Path, MigratedFile]) -> list[str]:
    store = preview(files)
    loaded = load_config(path, store=store)
    policy = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
    ctx = AnalysisContext(loaded.root, loaded.config, store=store)
    policy.validate_packages(ctx)
    return placement_changes(loaded.path, ctx)
