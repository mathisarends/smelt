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


class ParameterDependentBranch(Rule):
    scope = "test"
    name = "tests/parameter-dependent-branch"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A parametrized test checks an outcome only in a branch on its parameter.",
        rationale="Parametrization promises one scenario with different data. A branch on the parameter turns the test into several scenarios that share one body, so a reader cannot see which checks belong to which case and a check in the branch does not run for the others. This opt-in hint reports a test when an if statement or a match on names from a direct pytest.mark.parametrize decorator encloses a recognized outcome check. The condition may read attributes and items of a parameter, but no other name. Conditional expressions, branches that only prepare input, rebound parameters, indirect parameters, parametrized fixtures and class or module level marks are outside the check.",
        bad="@pytest.mark.parametrize('kind', ['file', 'directory'])\ndef test_delete(kind):\n    request = delete(kind)\n    assert request.method == 'DELETE'\n    if kind == 'directory':\n        assert request.params['recursive'] == 'true'",
        good="@pytest.mark.parametrize(\n    ('kind', 'params'),\n    [('file', {}), ('directory', {'recursive': 'true'})],\n)\ndef test_delete(kind, params):\n    request = delete(kind)\n    assert request.method == 'DELETE'\n    assert request.params == params",
        fix="Pass the differing expectation as a parameter so every case runs the same checks, or write one test per scenario when setup or assertions differ.",
        canonical=(
            "Keep one scenario per parametrized test and pass expectations as parameters"
        ),
        config=("rules", "tests.quality_exclude", "tests.assertion_helpers"),
        smell="Cases that run different checks hide behind one test name.",
        no_smell="Keep a branch whose cases share a real scenario and differ in one optional detail; suppress it with that reason.",
        repair="Pass the differing expectation as a parameter, or split the test by scenario.",
        subject="{test}",
    )
