from __future__ import annotations

from typing import TYPE_CHECKING, Any

from smelt.analysis.context import Index
from smelt.analysis.native import request
from smelt.config import ConfigError, ConfigIssue
from smelt.diagnostics.violation import Category, RuleDomain

from .base import RuleDoc
from .packs import PackedRule

if TYPE_CHECKING:
    from smelt.config import LoadedConfig

    from .base import RuleContract


def project_rules(loaded: LoadedConfig) -> list[RuleContract]:
    if not loaded.extensions:
        return []
    layers = set(loaded.config.architecture.layers)
    for member in loaded.config.members.values():
        if member.architecture:
            layers.update(member.architecture.layers)
    result: dict[str, Any] = request(
        "--internal-project-rules",
        {
            "files": loaded.extensions,
            "layers": sorted(layers),
            "members": sorted(loaded.config.workspace_packages),
        },
    )
    if error := result.get("error"):
        raise ConfigError([ConfigIssue("extensions", error)], loaded.path.name)
    rules: list[RuleContract] = []
    for entry in result["rules"]:
        if pack := entry["pack"]:
            rules.append(
                PackedRule(
                    entry["code"],
                    doc=pack["doc"],
                    roots=pack["roots"],
                    domain=RuleDomain(entry["domain"]),
                    requires=entry["requires"],
                )
            )
        else:
            rules.append(
                ProjectRule(
                    code=entry["code"],
                    hint=entry["hint"],
                    summary=entry["summary"],
                    domain=RuleDomain(entry["domain"]),
                    requires=entry["requires"],
                )
            )
    return rules


class ProjectRule:
    enabled_by_default = False
    category = Category.PROJECT
    integration: str | None = None
    import_roots: frozenset[str] = frozenset()

    def __init__(
        self,
        *,
        code: str,
        hint: str,
        summary: str,
        domain: RuleDomain,
        requires: list[str],
    ) -> None:
        self.requires = frozenset(Index(name) for name in requires)
        self.domain = domain
        self.code = code
        self.name = code
        self.doc = RuleDoc(
            summary=summary,
            rationale="",
            bad="",
            good="",
            fix=hint,
            canonical=hint,
            config=("extensions", "rules"),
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
