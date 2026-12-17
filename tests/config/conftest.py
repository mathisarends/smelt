from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

ROOT = (
    "version: 3\nproject: {workspace: uv, source_roots: [src], test_roots: [tests]}\n"
)
PYPROJECT = '[tool.uv.workspace]\nmembers = ["services/*", "packages/*"]\nexclude = ["packages/legacy"]\n'


def workspace(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    """A uv workspace with two members, an excluded one and a root test."""
    return write_project(
        tmp_path,
        {
            "pyproject.toml": PYPROJECT,
            "smelt.yml": ROOT,
            "services/api/src/api/__init__.py": "",
            "services/api/tests/test_api.py": "",
            "packages/core/src/core/__init__.py": "",
            "packages/legacy/src/legacy/__init__.py": "",
            "tests/test_e2e.py": "",
            **(files or {}),
        },
    )
