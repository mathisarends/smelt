from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from smelt.engine.check import CheckOptions
from smelt.engine.check_run import run_check
from smelt.engine.index_snapshot import index_snapshot
from smelt.engine.staged import staged_project

from .ruff_policy import check_staged_settings

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from smelt.config import LoadedConfig
    from smelt.diagnostics.report import Report


@dataclass(frozen=True, slots=True)
class VerificationProject:
    loaded: LoadedConfig
    config: Path
    inputs: tuple[Path, ...]

    def check(self) -> Report:
        return run_check(self.loaded, CheckOptions()).report


@contextmanager
def staged_verification(cwd: Path, config: str | None) -> Iterator[VerificationProject]:
    with staged_project(cwd, config) as staged, index_snapshot(staged) as tree:
        loaded = staged.loaded
        path = tree / loaded.path.relative_to(staged.repository)
        inputs = tuple(
            tree / file.relative_to(staged.repository) for file in loaded.inputs
        )
        check_staged_settings(tree, path.parent)
        yield VerificationProject(loaded, path, inputs)
