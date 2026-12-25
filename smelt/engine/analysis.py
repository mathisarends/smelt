from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.diagnostics.coverage import CoverageReport
    from smelt.diagnostics.violation import Violation


@dataclass(frozen=True, slots=True)
class Analysis:
    violations: tuple[Violation, ...]
    suppressed: int
    ignored: int
    coverage: CoverageReport
    modules: int
    paths: tuple[str, ...]
    configuration_diagnostics: tuple[Mapping[str, str], ...] = ()
