from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.context import Index
from smelt.analysis.native import request
from smelt.config.errors import ConfigError, ConfigIssue
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Integration, RuleDoc

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.config.loader import LoadedConfig
    from smelt.rules.base import GuideTarget, RuleContract


def project_rules(loaded: LoadedConfig) -> list[RuleContract]:
    if not loaded.extensions:
        return []
    layers = set(loaded.config.architecture.layers)
    for member in loaded.config.members.values():
        if member.architecture:
            layers.update(member.architecture.layers)
    result = request(
        "--internal-project-rules",
        {"files": loaded.extensions, "layers": sorted(layers)},
    )
    if error := result.get("error"):
        raise ConfigError([ConfigIssue("extensions", error)], loaded.path.name)
    return [
        ProjectRule(
            code=entry["code"],
            hint=entry["hint"],
            summary=entry["summary"],
            layer=entry["layer"],
        )
        for entry in result["rules"]
    ]


class ProjectRule:
    category = Category.PROJECT
    integration: Integration | None = None
    import_roots: frozenset[str] = frozenset()
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})

    def __init__(
        self, *, code: str, hint: str, summary: str, layer: str | None
    ) -> None:
        self.code = code
        self.name = code
        self.layer = layer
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
    def before_edit(self) -> bool:
        return self.doc.before_edit

    @property
    def config(self) -> tuple[str, ...]:
        return self.doc.config

    def explain(self) -> RuleDoc:
        return self.doc

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        if self.layer is None or (target.info and target.info.layer == self.layer):
            return self.doc.canonical
        return None
