from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Applicability(StrEnum):
    SAFE = "safe"
    UNSAFE = "unsafe"
    DISPLAY = "display"


class FixAvailability(StrEnum):
    ALWAYS = "always"
    SOMETIMES = "sometimes"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class TextEdit:
    line: int
    column: int
    end_line: int
    end_column: int
    original: str
    replacement: str

    def to_json(self) -> dict[str, Any]:
        return {
            "line": self.line,
            "column": self.column,
            "end_line": self.end_line,
            "end_column": self.end_column,
            "original": self.original,
            "replacement": self.replacement,
        }


@dataclass(frozen=True, slots=True)
class Fix:
    applicability: Applicability
    description: str
    edits: tuple[TextEdit, ...]

    def to_json(self) -> dict[str, Any]:
        return {
            "applicability": self.applicability.value,
            "description": self.description,
            "edits": [edit.to_json() for edit in self.edits],
        }


@dataclass(frozen=True, slots=True)
class SkippedFix:
    path: str | None
    rule: str
    line: int | None
    reason: str

    def to_json(self) -> dict[str, str | int | None]:
        return {
            "path": self.path,
            "rule": self.rule,
            "line": self.line,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class FixReport:
    applied: int = 0
    files: tuple[str, ...] = ()
    skipped: tuple[SkippedFix, ...] = ()
    pass_limit_reached: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "files": sorted(self.files),
            "skipped": [item.to_json() for item in dict.fromkeys(self.skipped)],
        }
