from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.cli import main
from tests.helpers import LAYERED_CONFIG, write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def clean_project(tmp_path: Path) -> Path:
    """A layered project without findings."""
    return write_project(
        tmp_path,
        {
            "smelt.yml": LAYERED_CONFIG,
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
            "app/application/__init__.py": "",
            "app/application/service.py": "from app import domain\n",
        },
    )


def run_cli(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    """The exit code, stdout and stderr of one command."""
    code = main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err
