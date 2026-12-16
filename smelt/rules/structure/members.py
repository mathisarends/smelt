from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc


class PreferPrivateSymbol(Rule):
    name = "visibility/prefer-private-symbol"
    code = name
    category = Category.VISIBILITY
    default_severity = Severity.WARNING
    activation = POLICIES["visibility/prefer-private-symbol"]
    requires = frozenset({Index.MEMBERS, Index.MODEL, Index.SYNTAX, Index.TESTS})
    doc = RuleDoc(
        summary="A public symbol has no observed production use beyond its visibility boundary.",
        rationale=(
            "Review module functions, ordinary instance methods, constants, type aliases and data "
            "attributes used only internally or from tests. The evidence distinguishes test-only "
            "access from an absence of callers. Explicit exports, public signatures, uncertain "
            "bindings and external attribute use can preserve the public API. The attribute "
            "boundary is configurable by class or module. Unscanned consumers, plugins and "
            "dynamic access can still require a public name. Check the usage scope before renaming."
        ),
        bad="def normalize(value):\n    return value.strip()\n\ndef display(value):\n    return normalize(value)",
        good="def _normalize(value):\n    return value.strip()\n\ndef display(value):\n    return _normalize(value)",
        fix="Check external consumers and collisions, then add a leading underscore and update callers, including tests. Keep intended public APIs with an explicit export, a package contract's public_symbols entry or a reasoned exception.",
        canonical="Keep implementation details private even when tests use them",
        config=(
            "rules",
            "style.public_attribute_boundary",
            "overrides",
            "architecture.packages.<name>.public_symbols",
            "project.test_roots",
        ),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str:
        boundary = ctx.contracts.public_attribute_boundary(target.module)
        return f"Keep functions, methods, constants and aliases private when only internal callers or tests use them. Make data attributes used only inside their {boundary} private"


class InternalStaticHelper(Rule):
    name = "layout/misplaced-static-helper"
    code = name
    category = Category.LAYOUT
    default_severity = Severity.HINT
    requires = frozenset({Index.MEMBERS})
    doc = RuleDoc(
        summary="An internal static helper can be reviewed for extraction to a private module function.",
        rationale=(
            "A helper that needs neither instance nor class state is often easier to find and reuse as a private module function. This package convention reviews direct sync/async methods carrying only the recognized builtin staticmethod decorator, including import aliases. Known or unresolved external same-named attribute access preserves static APIs. Classes with inheritance, subclasses or decorators, additional method decorators, special methods, __class__/super references and detected class-namespace dependencies are excluded. This is a placement preference, not proof of equivalent runtime behavior; external/dynamic consumers and definition-time dependencies still need review."
            " Excluded files, unselected packages and external consumers are unassessed; findings expose usage_scope so absence of observed callers is not mistaken for a whole-project proof."
        ),
        bad="class Browser:\n    @staticmethod\n    def _normalize(value):\n        return value.strip()\n    def send(self, value):\n        return self._normalize(value)",
        good="def _normalize(value):\n    return value.strip()\n\nclass Browser:\n    def send(self, value):\n        return _normalize(value)",
        fix="Move the helper to module scope with a leading underscore, remove @staticmethod, and update class/instance-qualified calls and callback references. Preserve annotations, defaults, evaluation order and dependencies; choose a distinct name if the module already binds it. Keep deliberate static APIs with a closest package rule set to off or reasoned suppression. No automatic extraction is performed.",
        canonical=(
            "Write internal static helpers as private module functions, not "
            "@staticmethod"
        ),
        config=("rules", "overrides", "project.test_roots"),
    )
