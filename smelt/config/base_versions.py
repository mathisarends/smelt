import os.path
from collections.abc import Mapping
from pathlib import Path

from smelt import __version__

from .errors import UPGRADE_GUIDE_URL, ConfigIssue

_READ_VERSION = 4


def version_issues(versions: Mapping[Path, object], project: Path) -> list[ConfigIssue]:
    issues: list[ConfigIssue] = []
    for file, version in versions.items():
        if file == project or not isinstance(version, int) or isinstance(version, bool):
            continue
        if version > _READ_VERSION:
            base = Path(os.path.relpath(file, project.parent))
            issues.append(
                ConfigIssue(
                    "extends",
                    f"{base.as_posix()} uses version {version}, which smelt "
                    f"{__version__} cannot read; upgrade smelt-cli; "
                    f"see {UPGRADE_GUIDE_URL}",
                )
            )
    return issues
