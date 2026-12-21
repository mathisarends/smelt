from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from smelt.cli import main
from tests.helpers import LAYERED_CONFIG, write_project

_REPOSITORY = Path(__file__).resolve().parents[2]
_IMPORTED_MODULES = """\
import sys
from smelt.cli import main
try:
    code = main(sys.argv[1:])
except SystemExit as exc:
    code = exc.code
print(*sys.modules, file=sys.stderr)
sys.exit(code)
"""


@pytest.fixture
def clean_project(tmp_path: Path) -> Path:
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
    code = main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def imported_modules(root: Path, *args: str) -> frozenset[str]:
    completed = subprocess.run(  # noqa: S603 -- A fixed script in this interpreter.
        [sys.executable, "-P", "-c", _IMPORTED_MODULES, *args],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(_REPOSITORY)},
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return frozenset(completed.stderr.split())
