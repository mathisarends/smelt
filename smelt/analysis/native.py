from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import sysconfig
import time
from importlib.metadata import PackageNotFoundError, distribution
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


def executable_sha256() -> str:
    with Path(_executable()).open("rb") as binary:
        return hashlib.file_digest(binary, "sha256").hexdigest()


def _executable() -> str:
    started = os.environ.get("SMELT_NATIVE_CLIENT")
    if started:
        return started
    name = "smelt.exe" if os.name == "nt" else "smelt"
    installed = Path(sysconfig.get_path("scripts")) / name
    if installed.is_file():
        return str(installed)
    if launcher := _wheel_launcher(name):
        return str(launcher)
    msg = "checks need the native smelt launcher, which is not installed"
    raise AnalysisError(msg)


def _wheel_launcher(name: str) -> Path | None:
    try:
        wheel = distribution("smelt-cli")
    except PackageNotFoundError:
        return None
    module = Path(str(wheel.locate_file("smelt/analysis/native.py")))
    loaded = Path(__file__)
    if module.resolve() != loaded.resolve():
        return None
    for entry in wheel.files or ():
        if entry.name == name and entry.parent.name in {"Scripts", "bin"}:
            path = Path(str(entry.locate()))
            if path.is_file():
                return path.resolve()
    return None
