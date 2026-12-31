import os.path
from collections.abc import Mapping
from pathlib import Path

from smelt import __version__

from .errors import UPGRADE_GUIDE_URL, ConfigIssue

MIN_VERSION = 5
CURRENT_VERSION = 6


def version_issues(versions: Mapping[Path, object], project: Path) -> list[ConfigIssue]:
    issues: list[ConfigIssue] = []
    for file, version in versions.items():
        if file == project or not isinstance(version, int) or isinstance(version, bool):
            continue
        base = Path(os.path.relpath(file, project.parent))
        if version < MIN_VERSION:
            issues.append(
                ConfigIssue(
                    "extends",
                    f"{base.as_posix()} uses version {version}. Use Smelt 0.40.0 and run smelt config migrate --write to upgrade the base and project together.",
                )
            )
        elif version > CURRENT_VERSION:
            issues.append(
                ConfigIssue(
                    "extends",
                    f"{base.as_posix()} uses version {version}, which smelt "
                    f"{__version__} cannot read; upgrade smelt-cli; "
                    f"see {UPGRADE_GUIDE_URL}",
                )
            )
    return issues
