from __future__ import annotations

import hashlib
from collections.abc import Mapping  # noqa: TC003 - persistent JSON validation
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, Self

from smelt.diagnostics.fixes import Fix  # noqa: TC001 - persistent JSON validation

DOCS_BASE_URL = "https://github.com/mathisarends/smelt/blob/main/docs/rules"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    HINT = "hint"

    @property
    def rank(self) -> int:
        return {"error": 3, "warning": 2, "hint": 1}[self.value]

    def at_least(self, other: Severity) -> bool:
        return self.rank >= other.rank


class Category(StrEnum):
    """The rule family; every rule name starts with its family and a slash.

    A rule that only reviews code written against one library belongs to the
    family of that library.
    """

    ARCHITECTURE = "architecture"
    API = "api"
    LAYOUT = "layout"
    VISIBILITY = "visibility"
    MODELING = "modeling"
    TYPING = "typing"
    COMPLEXITY = "complexity"
    IDIOMS = "idioms"
    DISHKA = "dishka"
    FASTAPI = "fastapi"
    FASTAPI_CANON = "fastapi-canon"
    PYDANTIC = "pydantic"
    TESTS = "tests"
    DOCS = "docs"
    META = "meta"


@dataclass(frozen=True, slots=True)
class ImportLink:
    importer: str
    imported: str
    line: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {"importer": self.importer, "imported": self.imported, "line": self.line}


@dataclass(frozen=True, slots=True)
class Violation:
    code: str
    rule: str
    severity: Severity
    message: str
    path: str | None = None
    line: int | None = None
    column: int | None = None
    end_line: int | None = None
    end_column: int | None = None
    source_module: str | None = None
    target_module: str | None = None
    import_chain: tuple[ImportLink, ...] = ()
    feature: str | None = None
    layer: str | None = None
    expected: Mapping[str, Any] | None = None
    hint: str | None = None
    # The architecture dependency behind an import finding, e.g. "user.domain ->
    # chat.domain": findings sharing one usually share one decision or fix.
    edge: str | None = None
    docs_url: str | None = None
    category: Category | None = field(default=None, compare=False)
    member: str | None = None
    fix: Fix | None = field(default=None, compare=False)

    def with_severity(self, severity: Severity) -> Self:
        return replace(self, severity=severity)

    def sort_key(self) -> tuple[str, int, int, str, str]:
        return (
            self.path or "",
            self.line or 0,
            self.column or 0,
            self.code,
            self.message,
        )

    @property
    def finding_id(self) -> str:
        """A short id, stable for the same finding at the same place; groups cite it."""
        payload = "\x1f".join(
            [
                self.code,
                self.path or "",
                str(self.line or 0),
                str(self.column or 0),
                self.message,
            ]
        )
        return hashlib.sha256(payload.encode()).hexdigest()[:12]

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.finding_id,
            "rule": self.rule,
            "severity": self.severity.value,
            "category": self.category.value if self.category else None,
            "message": self.message,
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "end_line": self.end_line,
            "end_column": self.end_column,
            "feature": self.feature,
            "layer": self.layer,
            "member": self.member,
            "source_module": self.source_module,
            "target_module": self.target_module,
            "edge": self.edge,
        }
        if self.import_chain:
            data["import_chain"] = [link.to_json() for link in self.import_chain]
        data["expected"] = dict(self.expected) if self.expected is not None else None
        data["hint"] = self.hint
        data["fix"] = self.fix.to_json() if self.fix is not None else None
        data["docs_url"] = self.docs_url
        return data


def docs_url(code: str) -> str:
    return f"{DOCS_BASE_URL}/{code}.md"
