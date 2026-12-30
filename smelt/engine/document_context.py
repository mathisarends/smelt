from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext


@dataclass(frozen=True, slots=True, kw_only=True)
class DocumentContext:
    excluded: bool
    planned: bool
    markdown: bool
    allowed: bool
    words: int | None
    pattern: str | None
    max_words: int | None
    remaining: int | None
    ignored: tuple[str, ...]
    paragraph_limit: int | None
    instruction_limit: int | None

    @classmethod
    def for_path(cls, ctx: AnalysisContext, path: str) -> Self | None:
        raw = ctx.files.document_briefs.get(path)
        if raw is None:
            return None
        instruction_limit = (
            ctx.config.max_instruction_words
            if path.rsplit("/", 1)[-1] in ("AGENTS.md", "CLAUDE.md")
            else None
        )
        return cls(
            excluded=raw["excluded"],
            planned=raw["planned"],
            markdown=raw["markdown"],
            allowed=raw["allowed"],
            words=raw["words"],
            pattern=raw["pattern"],
            max_words=raw["max_words"],
            remaining=raw["remaining"],
            ignored=tuple(raw["ignored"]),
            paragraph_limit=ctx.config.max_paragraph_words if raw["markdown"] else None,
            instruction_limit=instruction_limit,
        )

    def applies(self, name: str) -> bool:
        applicable = {
            "docs/excess-document-words": self.pattern is not None,
            "docs/missing-document-budget": self.markdown,
            "docs/forbidden-document": not self.allowed,
            "docs/excess-paragraph-words": self.paragraph_limit is not None,
            "docs/excess-instruction-words": self.instruction_limit is not None,
        }
        return (
            not self.excluded
            and name not in self.ignored
            and applicable.get(name, False)
        )

    def summary(self) -> str:
        if self.excluded:
            return "Excluded from checks"
        if self.max_words is None or self.remaining is None:
            return (
                "No matching budget"
                if self.words is None
                else f"No matching budget · {self.words:,} words"
            )
        balance = (
            f"{self.remaining:,} left"
            if self.remaining >= 0
            else f"{-self.remaining:,} over"
        )
        return f"Budget {self.max_words:,} words ({self.pattern}) · {self.words or 0:,} used · {balance}"

    def instruction(self, name: str, canonical: str) -> str:
        if name == "docs/excess-paragraph-words":
            return f"Keep each Markdown paragraph within {self.paragraph_limit} words"
        if name == "docs/excess-instruction-words":
            return f"Keep instructions including @imports within {self.instruction_limit} words"
        return canonical
