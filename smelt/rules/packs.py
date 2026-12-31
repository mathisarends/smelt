from __future__ import annotations

import json
from importlib.resources import files
from typing import TYPE_CHECKING, NamedTuple, NotRequired, TypedDict

from smelt.analysis.context import Index
from smelt.analysis.native import request
from smelt.config import ConfigError, ConfigIssue
from smelt.config.source import SourceStore
from smelt.diagnostics.violation import Category, RuleDomain

from .base import RuleDoc

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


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
        self,
        code: str,
        *,
        doc: PackDoc,
        roots: list[str],
        structure: bool,
        imports: bool = False,
    ) -> None:
        self.domain = RuleDomain.STYLE
        self.code = code
        self.name = code
        self.integration = code.partition("/")[0]
        self.import_roots = frozenset(roots)
        required = {Index.SYNTAX}
        if structure:
            required.add(Index.FILES)
        if imports:
            self.domain = RuleDomain.ARCHITECTURE
            required.add(Index.IMPORTS)
        self.requires = frozenset(required)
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


class BuiltPack(NamedTuple):
    name: str
    text: str


def build_pack(source: Path) -> BuiltPack:
    result = request(
        "--internal-project-rules",
        {
            "path": source.as_posix(),
            "source": SourceStore().read_text(source, encoding="utf-8-sig"),
        },
    )
    if error := result.get("error"):
        raise ConfigError([ConfigIssue("extensions", str(error))], source.name)
    manifest = result["manifest"]
    if not isinstance(manifest, dict) or not isinstance(
        name := manifest.get("namespace"), str
    ):
        raise ConfigError([ConfigIssue("extensions", "invalid rule pack")], source.name)
    return BuiltPack(name, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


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
