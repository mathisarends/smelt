from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class IndependentTestCaseLoop(Rule):
    scope = "test"
    code = "TST009"
    name = "tests/independent-case-loop"
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A small literal loop repeats a candidate independent arrange/action/assert case.",
        rationale="A failure in the first independent case prevents later loop iterations from running and obscures case selection. This opt-in review aid considers top-level loops over 2-12 literal list/tuple cases with per-iteration construction/action and assertions. It excludes branches, context managers, control transfers, accumulated state, attribute writes and calls on pre-existing receivers. These exclusions preserve common replay, ownership-handoff and transaction/stream lifecycles. Independence cannot be proven syntactically; repeated calls alone and line counts are not smells.",
        bad="def test_select():\n    for path in ['app/a.py', 'app/b.py']:\n        selected = select(path)\n        assert selected == ['app']",
        good="@pytest.mark.parametrize('path', ['app/a.py', 'app/b.py'], ids=['a', 'b'])\ndef test_select(path):\n    assert select(path) == ['app']",
        fix="Review whether cases are independent, then use pytest.mark.parametrize with meaningful IDs. Retain loops when later actions depend on earlier state.",
        canonical=(
            "Use pytest.mark.parametrize instead of looping over independent cases"
        ),
        config=("rules", "tests.quality_exclude"),
    )


class ParameterDependentBranch(Rule):
    scope = "test"
    code = "TST017"
    name = "tests/parameter-dependent-branch"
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
