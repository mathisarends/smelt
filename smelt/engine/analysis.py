"""What analyzing a project yields before debt, scope and comparison apply."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from smelt.diagnostics.violation import Violation


@dataclass(slots=True)
class Analysis:
    violations: list[Violation]
    suppressed: int
    # findings YAML ignore entries hid
    ignored: int
    coverage: dict[str, Any]
    modules: int
    paths: list[str]
    # configuration warnings only a complete check can judge: key, source, message
    configuration_warnings: list[dict[str, str]] = field(default_factory=list)
