from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.diagnostics.violation import Violation


@dataclass(frozen=True, slots=True)
class Analysis:
    violations: tuple[Violation, ...]
    suppressed: int
    ignored: int
    coverage: Mapping[str, Any]
    modules: int
    paths: tuple[str, ...]
    configuration_warnings: tuple[Mapping[str, str], ...] = ()
