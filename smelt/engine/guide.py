from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis import native
from smelt.analysis.errors import AnalysisError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from smelt.config.loader import LoadedConfig


def write_guide(
    loaded: LoadedConfig,
    cwd: Path,
    targets: Sequence[str],
    *,
    full: bool = False,
    as_json: bool = False,
) -> str:
    answer = native.request(
        "--internal-context",
        {
            "config": str(loaded.path),
            "cwd": str(cwd),
            "targets": list(targets),
            "full": full,
            "json": as_json,
        },
    )
    if "error" in answer:
        raise AnalysisError(str(answer["error"]))
    return str(answer["output"])
