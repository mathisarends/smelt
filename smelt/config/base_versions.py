"""Bases written for another smelt release than the one that reads them.

A project migrates its own files with ``smelt config migrate``. An installed
policy package changes only when it is upgraded, so its issues name the
package and its version instead of recommending the migration.
"""

import importlib.metadata
import os.path
from collections.abc import Iterable, Mapping
from pathlib import Path

from smelt import __version__
from smelt.config.bases import package_file
from smelt.config.errors import UPGRADE_GUIDE_URL, ConfigIssue

_READ_VERSION = 4
_OLDEST_VERSION = 3
_MIGRATE_COMMAND = "smelt config migrate"


def version_issues(
    versions: Mapping[Path, object], labels: Mapping[str, str], project: Path
) -> list[ConfigIssue]:
    """Bases whose declared version this release cannot read."""
    issues: list[ConfigIssue] = []
    for file, version in versions.items():
        if file == project or not isinstance(version, int) or isinstance(version, bool):
            continue
        label = labels.get(file.as_posix())
        if version > _READ_VERSION:
            name = (
                label
                if label is not None
                else Path(os.path.relpath(file, project.parent)).as_posix()
            )
            issues.append(ConfigIssue("extends", _newer(name, version, label)))
        elif version < _OLDEST_VERSION and label is not None:
            issues.append(
                ConfigIssue("extends", _outdated(label, f"version {version}"))
            )
    return issues


def collapse_installed(
    issues: Iterable[ConfigIssue], labels: Mapping[str, str]
) -> list[ConfigIssue]:
    """One issue per installed base whose settings an earlier smelt wrote."""
    former: dict[str, list[str]] = {}
    kept: list[ConfigIssue] = []
    for issue in issues:
        label = labels.get(Path(issue.source).as_posix()) if issue.source else None
        if label is not None and _MIGRATE_COMMAND in issue.message:
            former.setdefault(label, []).append(issue.path)
        else:
            kept.append(issue)
    collapsed = [
        ConfigIssue(
            "extends", _outdated(label, f"former settings ({', '.join(paths)})")
        )
        for label, paths in former.items()
    ]
    return [*collapsed, *kept]


def _newer(name: str, version: int, label: str | None) -> str:
    upgrade = "smelt-cli together with the package" if label else "smelt-cli"
    return (
        f"{name}{_distribution(label)} uses version {version}, which smelt "
        f"{__version__} cannot read; upgrade {upgrade}; see {UPGRADE_GUIDE_URL}"
    )


def _outdated(label: str, detail: str) -> str:
    return (
        f"{label}{_distribution(label)} uses {detail}, which smelt {__version__} no "
        "longer reads; upgrade the package together with smelt-cli "
        f"({_MIGRATE_COMMAND} does not change installed packages); "
        f"see {UPGRADE_GUIDE_URL}"
    )


def _distribution(label: str | None) -> str:
    """`` from <distribution> <version>`` for the package of an installed base."""
    reference = package_file(label) if label is not None else None
    if reference is None:
        return ""
    names = importlib.metadata.packages_distributions().get(reference.package, [])
    for name in names:
        try:
            return f" from {name} {importlib.metadata.version(name)}"
        except importlib.metadata.PackageNotFoundError:
            continue
    return ""
