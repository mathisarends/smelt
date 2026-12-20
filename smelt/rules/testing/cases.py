from __future__ import annotations

from smelt.analysis.context import AnalysisContext, Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import GuideTarget, Rule, RuleDoc


class IndependentTestCaseLoop(Rule):
    scope = "test"
    activation = POLICIES["tests/independent-case-loop"]
    name = "tests/independent-case-loop"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A small literal loop repeats a candidate independent arrange/action/assert case.",
        rationale="A failure in the first independent case prevents later loop iterations from running and obscures case selection. This opt-in review aid considers top-level loops over 2-12 literal list/tuple cases with per-iteration construction/action and assertions. It excludes branches, context managers, control transfers, accumulated state, attribute writes and calls on pre-existing receivers. These exclusions preserve common replay, ownership-handoff and transaction/stream lifecycles. Independence cannot be proven syntactically; repeated calls alone and line counts are not smells. Set rules.tests/independent-case-loop.exception_loops to true to also review such a loop when its whole body is one pytest.raises block with a single call that reads the loop variable. The call must name a function, a constructor or a class method of a project class, and its arguments must be built from literals, loop variables, parametrized arguments and further calls of this kind. Methods of existing objects, values from setup or fixtures, captured exceptions and cases that are not literals stay out.",
        bad="def test_select():\n    for path in ['app/a.py', 'app/b.py']:\n        selected = select(path)\n        assert selected == ['app']",
        good="@pytest.mark.parametrize('path', ['app/a.py', 'app/b.py'], ids=['a', 'b'])\ndef test_select(path):\n    assert select(path) == ['app']",
        fix="Review whether cases are independent, then use pytest.mark.parametrize with meaningful IDs. Retain loops when later actions depend on earlier state. When an exception loop shares its test with setup or later checks, move it into its own test first, so that work does not run once per case. Keep the exception type and match.",
        canonical=(
            "Use pytest.mark.parametrize instead of looping over independent cases"
        ),
        config=(
            "rules",
            "rules.tests/independent-case-loop.exception_loops",
            "tests.quality_exclude",
        ),
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        if ctx.config.tests.exception_loops:
            return f"{self.doc.canonical}, also when each case expects an exception"
        return super().guide(ctx, target)
