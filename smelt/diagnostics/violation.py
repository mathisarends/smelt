from __future__ import annotations

import hashlib
from collections.abc import Mapping  # noqa: TC003 - persistent JSON validation
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, NamedTuple, Self

from .fixes import Fix  # noqa: TC001 - persistent JSON validation

DOCS_BASE_URL = "https://github.com/mathisarends/smelt/blob/main/docs/rules"
IMPORT_CYCLE = "architecture/import-cycle"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
    HINT = "hint"

    @property
    def rank(self) -> int:
        return {"error": 3, "warning": 2, "hint": 1}[self.value]

    def at_least(self, other: Severity) -> bool:
        return self.rank >= other.rank


class SortKey(NamedTuple):
    path: str
    line: int
    column: int
    code: str
    message: str


class Category(StrEnum):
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
    PROJECT = "project"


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
    expected: Mapping[str, Any] | None = (
        None  # smelt: ignore[typing/untyped-dict-field] -- Each rule owns the shape of its evidence, and the JSON report passes it through.
    )
    hint: str | None = None
    edge: str | None = None
    docs_url: str | None = None
    category: Category | None = field(default=None, compare=False)
    member: str | None = None
    fix: Fix | None = field(default=None, compare=False)

    @property
    def is_transitive(self) -> bool:
        return self.code != IMPORT_CYCLE and len(self.import_chain) > 1

    @property
    def usage_limited(self) -> bool:
        return bool((self.expected or {}).get("usage_scope"))

    def with_severity(self, severity: Severity) -> Self:
        return replace(self, severity=severity)

    def sort_key(self) -> SortKey:
        return SortKey(
            self.path or "",
            self.line or 0,
            self.column or 0,
            self.code,
            self.message,
        )

    @property
    def finding_id(self) -> str:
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
    if code.startswith("project/"):
        return f"{DOCS_BASE_URL.removesuffix('/rules')}/project-rules.md"
    return f"{DOCS_BASE_URL}/{code}.md"
