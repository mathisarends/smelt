from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, NamedTuple

from smelt.config import load_config

from .check import CheckOptions
from .check_run import run_check
from .config_migration import convert_bindings
from .legacy_bindings import WasBlocking
from .migrated_files import preview

if TYPE_CHECKING:
    from pathlib import Path

    from .migrated_files import MigratedFile


class Impact(NamedTuple):
    rule: str
    path: str


def review_bindings(path: Path, files: dict[Path, MigratedFile]) -> Counter[Impact]:
    was_blocking = WasBlocking(path, preview(files))
    convert_bindings(path, files)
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
