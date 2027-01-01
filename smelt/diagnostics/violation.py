from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, NamedTuple

from .fixes import Fix  # noqa: TC001 - persistent JSON validation

DOCS_BASE_URL = "https://github.com/mathisarends/smelt/blob/main/docs/rules"
IMPORT_CYCLE = "architecture/import-cycle"


# smelt: open-mapping -- Each rule owns the shape of its evidence.
type RuleEvidence = Mapping[str, Any]


class SortKey(NamedTuple):
    path: str
    line: int
    column: int
    code: str
    message: str


class RuleDomain(StrEnum):
    STYLE = "style"
    ARCHITECTURE = "architecture"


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
    expected: RuleEvidence | None = None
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
    if code.startswith("project/") or (
        "/" in code and code.partition("/")[0] not in Category
    ):
        return f"{DOCS_BASE_URL.removesuffix('/rules')}/project-rules.md"
    return f"{DOCS_BASE_URL}/{code}.md"
