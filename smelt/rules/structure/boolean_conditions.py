from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import GuideTarget, Rule, RuleDoc

_SCOPE = (
    "Smelt checks production `if`, `elif` and `while` tests, conditional expression "
    "tests, match guards and direct returns from functions annotated `bool` or "
    "`'bool'`, including `return bool(expression)`. It uses the spelling "
    "of `bool` without resolving aliases or inferring types. Each rule reports "
    "a connected condition once. Parentheses and `not` preserve the path through "
    "`and` and `or`. Calls and comparisons are single terms. Assignments, "
    "unannotated returns and comprehension filters are outside this review."
)


class ExcessBooleanTerms(Rule):
    name = "complexity/excess-boolean-terms"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A condition combines more terms than the configured limit.",
        rationale=(
            "A long condition can hide separate decisions. Count each operand "
            "at the leaves of an and/or expression, including repeated operands. "
            "For example, `a and not (b or c)` has three terms. " + _SCOPE
        ),
        bad=(
            "if loaded and has_body and not (busy or limited or animating) and quiet:\n"
            "    publish()"
        ),
        good=(
            "def ready_to_publish() -> bool:\n"
            "    if not loaded or not has_body or busy or limited or animating:\n"
            "        return False\n"
            "    return quiet\n\n"
            "if ready_to_publish():\n"
            "    publish()"
        ),
        fix=(
            "Name a group of tests that answers one question, or handle a separate "
            "failure case with an early exit. Keep short-circuit evaluation and "
            "side effects in order. Set max on the rule or a package override "
            "(default 5, minimum 1)."
        ),
        canonical="Keep conditions within the term limit by naming separate decisions",
        config=("rules", "overrides"),
        smell="One condition joins more terms than the configured maximum.",
        no_smell="A short condition or an ordinary value fallback.",
        repair="Name a cohesive test or use an early exit without changing evaluation order.",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str:
        limit, _ = ctx.contracts.threshold(target.module, "max_boolean_terms")
        noun = "term" if limit == 1 else "terms"
        return f"Use at most {limit} {noun} per condition and name separate decisions"


class ExcessBooleanNesting(Rule):
    name = "complexity/excess-boolean-nesting"
    code = name
    category = Category.COMPLEXITY
    default_severity = Severity.HINT
    requires = frozenset({Index.SYNTAX})
    doc = RuleDoc(
        summary="A condition switches between and/or operators too often on one path.",
        rationale=(
            "Repeated changes of operator make it harder to follow which alternatives "
            "belong together. Count the most switches along any path from the root "
            "operator to a term. In `(a or b) and (c or d)` each path switches "
            "once. The expression `a and (b or (c and d))` switches twice "
            "on the path to `d`. " + _SCOPE
        ),
        bad="if active and (ready or (cached and not expired)):\n    serve()",
        good=(
            "def cache_is_valid() -> bool:\n"
            "    return cached and not expired\n\n"
            "if active and (ready or cache_is_valid()):\n"
            "    serve()"
        ),
        fix=(
            "Name the inner decision. Keep calls behind their original guards "
            "so skipped work stays lazy. Set max on the rule or a package "
            "override (default 1). A limit of 0 flags every mix of and/or "
            "within a connected condition."
        ),
        canonical="Limit switches between and/or operators along each path in a condition",
        config=("rules", "overrides"),
        smell="One path through a condition alternates operators too often.",
        no_smell="Repeated use of one operator, or sibling groups within the limit.",
        repair="Name the inner decision and preserve short-circuit evaluation.",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str:
        limit, _ = ctx.contracts.threshold(target.module, "max_boolean_nesting")
        noun = "switch" if limit == 1 else "switches"
        return f"Allow at most {limit} {noun} between and/or operators per path in a condition"
