from __future__ import annotations

import json
from importlib.resources import files
from typing import TYPE_CHECKING, NotRequired, TypedDict

from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category

from .base import RuleDoc

if TYPE_CHECKING:
    from collections.abc import Iterator


class PackDoc(TypedDict):
    summary: str
    canonical: str
    fix: str
    rationale: NotRequired[str]
    bad: NotRequired[str]
    good: NotRequired[str]
    smell: NotRequired[str]
    no_smell: NotRequired[str]
    repair: NotRequired[str]
    subject: NotRequired[str]


class PackedRule:
    category = Category.PROJECT
    enabled_by_default = False

    def __init__(
        self, code: str, *, doc: PackDoc, roots: list[str], structure: bool
    ) -> None:
        self.code = code
        self.name = code
        self.integration = code.partition("/")[0]
        self.import_roots = frozenset(roots)
        self.requires = frozenset(
            {Index.SYNTAX, Index.FILES} if structure else {Index.SYNTAX}
        )
        self.doc = RuleDoc(
            **doc,
            config=("extensions", "rules", "overrides"),
            before_edit=True,
        )

    @property
    def summary(self) -> str:
        return self.doc.summary

    @property
    def config(self) -> tuple[str, ...]:
        return self.doc.config

    def explain(self) -> RuleDoc:
        return self.doc


def legacy_pack_rules() -> Iterator[PackedRule]:
    for file in files("smelt").joinpath("packs").iterdir():
        if file.name.endswith(".json"):
            data = json.loads(file.read_text(encoding="utf-8"))
            for entry in data["rules"]:
                yield PackedRule(
                    f"{data['namespace']}/{entry['name']}",
                    doc=entry["doc"],
                    roots=entry["imports"],
                    structure=entry["selector"]["kind"]
                    in {"separate-declarations", "forwarding-factory"},
                )
