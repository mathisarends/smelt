from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, NamedTuple

from smelt.config import ConfigError, load_config
from smelt.config.locations import config_files, raw_config
from smelt.diagnostics.violation import Severity

from .check import CheckOptions
from .check_run import run_check
from .config_migration import renamed_config
from .migrated_files import preview, shown_path
from .migration import binding_policy

if TYPE_CHECKING:
    from pathlib import Path

    from .migrated_files import MigratedFile


_LEGACY_LAYOUT = 3


class Impact(NamedTuple):
    rule: str
    level: str
    path: str


class BindingReview(NamedTuple):
    files: dict[Path, MigratedFile]
    findings: Counter[Impact]


def review_bindings(path: Path) -> BindingReview:
    report = run_check(load_config(path), CheckOptions()).report
    files = renamed_config(path)
    _convert_bindings(path, files)
    findings = Counter(
        Impact(v.rule, v.severity.value, v.path or "<project>")
        for v in report.violations
        if v.severity != Severity.ERROR
    )
    findings.update(
        Impact(issue.key, "configuration", issue.path)
        for issue in report.configuration_diagnostics
    )
    return BindingReview(files, findings)


def _convert_bindings(path: Path, files: dict[Path, MigratedFile]) -> None:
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
        except ConfigError as exc:
            raise ConfigError(exc.issues, shown_path(source, path.parent)) from exc
