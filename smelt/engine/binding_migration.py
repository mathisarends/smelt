from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, NamedTuple

from smelt.config import ConfigError, load_config
from smelt.config.locations import config_files, raw_config

from .check import CheckOptions
from .check_run import run_check
from .legacy_bindings import LegacyRoot, WasBlocking
from .migrated_files import MigratedFile, preview, shown_path
from .migration import binding_policy, split_rules
from .rules.renaming import rename_rules

if TYPE_CHECKING:
    from pathlib import Path

_LEGACY_LAYOUT = 3


class Impact(NamedTuple):
    rule: str
    path: str


def renamed_config(path: Path) -> dict[Path, MigratedFile]:
    inputs = config_files(path)
    files = {
        source: MigratedFile(source) for source in (*inputs.project, *inputs.members)
    }
    for source, file in files.items():
        try:
            file.apply(split_rules(file.after))
            renamed = rename_rules(file.after)
        except ConfigError as exc:
            raise ConfigError(
                exc.issues, shown_path(source, inputs.project[-1].parent)
            ) from exc
        file.apply(renamed)
        if file.notes:
            file.update_schema()
    return files


def review_bindings(path: Path, files: dict[Path, MigratedFile]) -> Counter[Impact]:
    original = preview(files)
    previous = convert_bindings(path, files)
    was_blocking = WasBlocking(path, original, previous)
    loaded = load_config(path, store=preview(files))
    outcome = run_check(loaded, CheckOptions())
    report = outcome.report
    findings = Counter(
        Impact(v.rule, v.path or "<project>")
        for v in report.violations
        if not was_blocking(v, outcome.context)
    )
    findings.update(
        Impact(issue.key, issue.path) for issue in report.configuration_diagnostics
    )
    return findings


def convert_bindings(path: Path, files: dict[Path, MigratedFile]) -> LegacyRoot:
    store = preview(files)
    inputs = config_files(path, store=store)
    previous = LegacyRoot(inputs.project[-1], store)
    project = previous.raw
    inherited_layers: set[str] = set()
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
        project_layers = inherited_layers if source in inputs.project else None
        try:
            file.apply(
                binding_policy(
                    file.after, legacy_path=legacy_path, inherited_layers=project_layers
                )
            )
            file.update_schema()
        except ConfigError as exc:
            raise ConfigError(exc.issues, shown_path(source, path.parent)) from exc
    return previous
