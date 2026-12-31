from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

from .installs import git

if TYPE_CHECKING:
    from pathlib import Path

SELF_CHECK = ("check", "--strict-coverage")
CHECK_EXIT_CODES = (0, 1)
_POLICY_FILES = (
    "smelt.yml",
    ".smelt/architecture.yml",
    ".smelt/docs.yml",
    "smelt/policy/style.yml",
    "smelt/policy/base.yml",
    "policies/house_policy/base.yml",
)


def executable(root: Path) -> Path:
    scripts = "Scripts" if os.name == "nt" else "bin"
    suffix = ".exe" if os.name == "nt" else ""
    return root / ".venv" / scripts / f"smelt{suffix}"


def shared_sources(
    roots: dict[str, Path], smelts: dict[str, Path], *, parent: Path
) -> dict[str, Path]:
    candidate = roots[list(roots)[-1]]
    sources = {}
    for name, root in roots.items():
        source = parent / "sources" / name
        if not source.exists():
            source.parent.mkdir(parents=True, exist_ok=True)
            git(candidate, "clone", "--quiet", "--shared", ".", str(source))
            _copy_policy(root, source)
        sources[name] = source if _is_checkable(smelts[name], source) else root
        sys.stdout.write(f"{name} checks {sources[name]}\n")
        sys.stdout.flush()
    return sources


def _copy_policy(root: Path, source: Path) -> None:
    for policy_file in _POLICY_FILES:
        if (root / policy_file).exists():
            (source / policy_file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / policy_file, source / policy_file)


def _is_checkable(smelt: Path, source: Path) -> bool:
    completed = subprocess.run(
        [str(smelt), *SELF_CHECK], cwd=source, capture_output=True, check=False
    )
    return completed.returncode in CHECK_EXIT_CODES
