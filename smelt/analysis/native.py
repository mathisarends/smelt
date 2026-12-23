from __future__ import annotations

import json
import os
import subprocess
import sys
import sysconfig
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .errors import AnalysisError

if TYPE_CHECKING:
    from smelt.config.documents import JsonObject


def request(flag: str, payload: dict[str, Any]) -> JsonObject:
    started = time.perf_counter()
    result = subprocess.run(
        [_executable(), flag],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "VIRTUAL_ENV": sys.prefix},
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if os.environ.get("SMELT_PROFILE"):
        elapsed = (time.perf_counter() - started) * 1000
        sys.stderr.write(result.stderr)
        sys.stderr.write(f"smelt profile: {flag} took {elapsed:.1f} ms in total\n")
    try:
        data = json.loads(result.stdout)
    except ValueError:
        detail = result.stderr.strip() or f"exit status {result.returncode}"
        raise AnalysisError(f"the native core failed: {detail}") from None
    if not isinstance(data, dict):
        raise AnalysisError("the native core printed no JSON object")
    return data


def _executable() -> str:
    started = os.environ.get("SMELT_NATIVE_CLIENT")
    if started:
        return started
    name = "smelt.exe" if os.name == "nt" else "smelt"
    installed = Path(sysconfig.get_path("scripts")) / name
    if installed.is_file():
        return str(installed)
    msg = "checks need the native smelt launcher, which is not installed"
    raise AnalysisError(msg)
