"""Expose a project's declarations through the same catalog as built-in rules."""

from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import RuleDoc

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.config.project_rules import Rule as Declaration
    from smelt.rules.base import GuideTarget


class ProjectRule:
    """Catalog entry for a loaded declaration."""

    category = Category.PROJECT
    default_severity = Severity.WARNING
    requires = frozenset({Index.SYNTAX})

    def __init__(self, declaration: Declaration) -> None:
        self._declaration = declaration
        self.code = declaration.name
        self.name = declaration.name

    def explain(self) -> RuleDoc:
        rule = self._declaration
        match = rule.match
        matcher = "calls" if match.kind == "call" else "references"
        declaration = f"{matcher}.to({match.target!r})"
        if match.layer is not None:
            declaration += f".in_layer({match.layer!r})"
        if match.excluded_modules:
            modules = ", ".join(repr(module) for module in match.excluded_modules)
            declaration += f".outside({modules})"
        return RuleDoc(
            summary=rule.message,
            rationale=(
                f"Matches `{declaration}`."
                if match.kind == "reference" or match.excluded_modules
                else ""
            ),
            bad=f"{match.target}()" if match.kind == "call" else match.target,
            good="",
            fix=rule.guide,
            canonical=rule.guide,
            config=("rules",),
        )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        match = self._declaration.match
        if any(
            target.module == module or target.module.startswith(f"{module}.")
            for module in match.excluded_modules
        ):
            return None
        layer = match.layer
        if layer is None or (target.info and target.info.layer == layer):
            return self._declaration.guide
        return None
