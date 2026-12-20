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


class MissingCaseId(Rule):
    scope = "test"
    activation = POLICIES["tests/missing-case-id"]
    name = "tests/missing-case-id"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="At least two container cases in a pytest table lack explicit IDs.",
        rationale=(
            "A failure such as samples1 can send a reader back to count rows. "
            "This hint groups unnamed rows of a direct pytest.mark.parametrize list or tuple "
            "when every value in a row is a list, tuple, dictionary or set expression. "
            "A single string name takes the entire row as its value. A sequence of names unpacks it. "
            "Set max_string_length to also count single-column strings or bytes longer than "
            "that many characters or bytes. No length limit applies by default. "
            "Explicit ids, indirect parameters, uncertain arity, unpacked rows and visible "
            "pytest_make_parametrize_id hooks are excluded. Rows with pytest.param(id=...) "
            "are already named. External plugins may change the IDs pytest displays."
        ),
        bad="""@pytest.mark.parametrize("samples", [[], [7]])
def test_stdev_requires_two_samples(samples):
    with pytest.raises(StatisticsError):
        stdev(samples)""",
        good="""@pytest.mark.parametrize(
    "samples",
    [
        pytest.param([], id="empty"),
        pytest.param([7], id="one-sample"),
    ],
)
def test_stdev_requires_two_samples(samples):
    with pytest.raises(StatisticsError):
        stdev(samples)""",
        fix="Name the difference between these cases with pytest.param(..., id=...). Check any saved node IDs after renaming.",
        canonical="Name container cases with pytest.param(..., id=...) so a failure identifies the scenario",
        config=(
            "rules",
            "rules.tests/missing-case-id.max_string_length",
            "tests.quality_exclude",
        ),
        subject="{test}",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        maximum = ctx.config.tests.max_string_length
        if maximum is None:
            return super().guide(ctx, target)
        return f"Name container cases and single string or bytes inputs longer than {maximum} characters or bytes with pytest.param(..., id=...)"


class RedundantParametrization(Rule):
    scope = "test"
    name = "tests/redundant-parametrization"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A pytest decorator supplies a single fixed scalar to one parameter.",
        rationale=(
            "Reading a constant at its use avoids following a test argument back to a one-row table. "
            "The hint requires one resolved pytest.mark.parametrize decorator with only argnames "
            "and argvalues. It skips pytest.param wrappers, additional marks or options, dynamic "
            "values, request arguments, visible fixture bindings and custom ID hooks. "
            "External fixtures and plugins may still depend on the case."
        ),
        bad="""@pytest.mark.parametrize("value", [15])
def test_integer_root_rounds_down(value):
    assert isqrt(value) == 3""",
        good="""def test_integer_root_rounds_down():
    assert isqrt(15) == 3""",
        fix="Move the fixed value into the test and remove its parameter. Keep parametrization when setup or selection relies on the case.",
        canonical="Use a fixed scalar directly in the test when it is the only case",
        config=("rules", "tests.quality_exclude"),
        subject="{test}",
    )


class ParameterDependentBranch(Rule):
    scope = "test"
    activation = POLICIES["tests/parameter-dependent-branch"]
    name = "tests/parameter-dependent-branch"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A parametrized test checks an outcome only in a branch on its parameter.",
        rationale="Parametrization promises one scenario with different data. A branch on the parameter turns the test into several scenarios that share one body, so a reader cannot see which checks belong to which case and a check in the branch does not run for the others. This opt-in hint reports a test when an if statement or a match on names from a direct pytest.mark.parametrize decorator encloses a recognized outcome check. The condition may read attributes and items of a parameter, but no other name. Branches that only prepare input, rebound parameters, indirect parameters, parametrized fixtures and class or module level marks are outside the check. By default conditional expressions are ignored. Set expected_values to true to also review a top-level assert whose right side selects two distinct scalar literals with a conditional expression. Equality accepts scalar literals, identity accepts True, False and None. The condition must read only direct parameters and constants. A local assigned once before the comparison and read only there also qualifies. An existing guarded check takes precedence.",
        bad="@pytest.mark.parametrize('kind', ['file', 'directory'])\ndef test_delete(kind):\n    request = delete(kind)\n    assert request.method == 'DELETE'\n    if kind == 'directory':\n        assert request.params['recursive'] == 'true'",
        good="@pytest.mark.parametrize(\n    ('kind', 'params'),\n    [('file', {}), ('directory', {'recursive': 'true'})],\n)\ndef test_delete(kind, params):\n    request = delete(kind)\n    assert request.method == 'DELETE'\n    assert request.params == params",
        fix="Pass the differing expectation as a parameter so every case runs the same checks, or write one test per scenario when setup or assertions differ.",
        canonical=(
            "Keep one scenario per parametrized test and pass expectations as parameters"
        ),
        config=(
            "rules",
            "rules.tests/parameter-dependent-branch.expected_values",
            "tests.quality_exclude",
            "tests.assertion_helpers",
        ),
        smell="Cases that run different checks hide behind one test name.",
        no_smell="Keep a branch whose cases share a real scenario and differ in one optional detail; suppress it with that reason.",
        repair="Pass the differing expectation as a parameter, or split the test by scenario.",
        subject="{test}",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        if ctx.config.tests.expected_values:
            return "Run the same checks for every case and pass conditional expected values beside their inputs"
        return super().guide(ctx, target)
