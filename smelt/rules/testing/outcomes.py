from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class TestWithoutOutcomeCheck(Rule):
    scope = "test"
    name = "tests/missing-outcome-check"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        before_edit=True,
        summary="A collected test has no recognized explicit outcome assertion.",
        rationale=(
            "A test that merely calls production code can pass when its result is wrong. This opt-in syntactic check accepts assert (except literal assert True), pytest.raises/warns/deprecated_call, unittest.TestCase assertions, known Mock/AsyncMock interaction assertion methods, awaited typed Event.wait observations bounded by wait_for or timeout contexts that raise on expiry, and configured qualified helpers. A move_on_after scope or a configured timeout helper alone does not establish outcome evidence. Mock receivers come from recognized constructors, aliases, patch results or explicit fixture annotations, never arbitrary assert_* method names. It also follows one direct call to an unambiguous, undecorated, non-generator helper in the same file, including nested helpers and async helpers explicitly awaited or passed to asyncio.run. Uncalled definitions, unexecuted coroutines, imported helper bodies, fixture execution, callbacks and further helper calls are not inferred. A nested callback may update a helper-local counter. A try/finally preserves helper evidence when there is no exception handler and cleanup cannot return, break or continue. Possibly swallowed helper assertions supply no evidence. Known raising timeout contexts retain it. Directly called project context managers also retain it when the exit method has no return value other than None or False, or a contextlib manager yields once without handlers, nested scopes or cleanup control transfers. An annotation alone is insufficient. It neither proves assertions execute nor judges their strength; a frozen scheduler clock can also defeat a timeout. Positive validation/smoke tests can be intentional exceptions."
            " Checked inline Python subprocesses using an unshadowed sys.executable and literal or locally bound script text can provide direct top-level assert evidence. Arguments after -c CODE belong to the script. Unless -I or -E ignores the environment, an explicit env must rule out PYTHONOPTIMIZE, including unknown keys and expansions. Dynamic scripts, files, optimized Python, shell commands and unchecked exits remain unknown. No analyzed code is executed."
        ),
        bad="def test_deactivate():\n    deactivate_user(1)",
        good="def test_deactivate():\n    user = deactivate_user(1)\n    assert user.status == 'inactive'",
        fix="Assert a concrete result or observable state, check the expected exception/warning, or configure a known assertion helper. Use a reasoned exception for deliberate smoke/interaction tests. Do not add a meaningless assertion to silence the finding. helper_review gives call locations and known reasons for missing evidence: imported bodies, unexecuted local coroutines, possible swallowing, or no recognized evidence within one hop. These explain an inference boundary, not proof that a helper contains no assertions.",
        canonical="Assert a concrete outcome in every test",
        config=(
            "rules",
            "tests.assertion_helpers",
            "tests.quality_exclude",
        ),
    )


class TestOnlyChecksPossiblyEmptyData(Rule):
    scope = "test"
    name = "tests/vacuous-assertion"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="Every recognized outcome can be skipped or pass trivially on empty input.",
        rationale=(
            "Assertions confined to a result-dependent loop never execute if the result is empty. A positive all(...) assertion also accepts an empty collection. This opt-in review aid reports tests whose entire recognized evidence has one of these shapes, including assertions inside one directly executed same-file helper. Empty iteration inside a helper or around its call remains subject to review. Literal nonempty iteration without filters, explicit empty-result comparisons and tests with an additional independent outcome check are retained. It does not prove collection cardinality, reachability or test effectiveness, and can flag intentional universal properties over empty collections."
            " An if or match whose outcome checks can all be skipped is also reviewed. "
            "An explicit else or unguarded catch-all case with checks on every branch "
            "is retained, including branches that call pytest.fail or pytest.skip. Conditions based only on "
            "direct pytest.mark.parametrize inputs or recognized platform and environment "
            "reads are exempt. Runtime reachability and match exhaustiveness beyond "
            "the catch-all shape are not inferred."
            " Checked inline Python subprocesses using an unshadowed sys.executable and literal or locally bound script text can provide direct top-level assert evidence. Arguments after -c CODE belong to the script. Unless -I or -E ignores the environment, an explicit env must rule out PYTHONOPTIMIZE, including unknown keys and expansions. Dynamic scripts, files, optimized Python, shell commands and unchecked exits remain unknown. No analyzed code is executed."
        ),
        bad="def test_codegen():\n    for name, content in generate().items():\n        assert committed[name] == content",
        good="def test_codegen():\n    assert generate() == independently_loaded_committed_files()",
        fix="Compare the complete result with an independent expectation, check expected presence before universal checks or assert the expected condition before checking its fields.",
        canonical=(
            "Check expected presence or the complete result, not only checks "
            "that pass on empty data"
        ),
        config=(
            "rules",
            "tests.assertion_helpers",
            "tests.quality_exclude",
        ),
    )


class OpaqueAssertion(Rule):
    scope = "test"
    name = "tests/opaque-assertion"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A membership assertion hides the compared values inside any().",
        rationale=(
            "When any() fails, pytest can show a boolean and a generator object. "
            "A membership check over a small list of safe fields shows what the test saw. "
            "This opt-in rule reviews assert any(...) and assert not any(...) without "
            "a message. It requires the resolved builtin, one unfiltered synchronous "
            "generator with a simple target, and a single == comparison. The left side "
            "reads a field or literal key of the target. The right side is a constant "
            "or a reference independent of that name. References and the iterable may "
            "use attributes and literal subscripts. Calls, computed keys and all() "
            "are outside the check. It cannot infer size, sensitivity or side effects."
        ),
        bad=(
            "def test_export_includes_csv(paths):\n"
            "    assert any(path.suffix == '.csv' for path in paths)"
        ),
        good=(
            "def test_export_includes_csv(paths):\n"
            "    assert '.csv' in [path.suffix for path in paths]"
        ),
        fix=(
            "Use in or not in on a small list of safe fields. Materializing a list "
            "reads every item and may expose data in logs. For streams, expensive "
            "reads or sensitive values, keep short-circuiting and add a safe assertion message."
        ),
        canonical="Show the values behind membership checks or add a safe failure message",
        config=("rules", "tests.quality_exclude"),
    )


class EchoedExpectation(Rule):
    scope = "test"
    name = "tests/echoed-expectation"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="Every outcome check in a test compares a result with a value the test configured itself.",
        rationale=(
            "A test that expects exactly what it configured stays green when the behaviour breaks; only broken wiring turns it red. "
            "Two forms are recognized. kind mock_return compares a result with <mock>.return_value, or with the same name or literal the test configured as a return value: an assignment to return_value, or return_value= in a recognized Mock, AsyncMock, MagicMock, create_autospec or patch call, including decorators and pytest-mock. "
            "kind constructor_argument reads back a keyword argument from a project class the test constructed, x = Cls(k=v) followed by assert x.k == v, when nothing between the two uses x. "
            "Only == and is comparisons, unittest assertEqual and assertIs count. "
            "A test is reported only when every recognized outcome check is such an echo or a mock interaction assertion; one independent check keeps it. "
            "None, booleans, zero and empty literals are too common to count as echoes, and values that differ, such as normalised or derived ones, are never echoes. "
            "A callable configured with several values lets the test check which one the subject picks, so none of them counts; neither does the return value of a replaced clock, such as now, time or monotonic, which the subject stamps. "
            "Tests named for acceptance, with accept, allow, valid, permit or tolerate in the name, are positive validation tests: constructing the object is their check, so their constructor arguments are not echoes. "
            "Defaults copied from the source, positional constructor arguments, fixtures and helpers that configure return values are not inferred."
        ),
        bad=(
            "async def test_create_page():\n"
            "    client = AsyncMock(spec=Client)\n"
            "    client.create_page.return_value = page\n"
            "    result = await Pages(client).create(title='Plan')\n"
            "    assert result is page"
        ),
        good=(
            "async def test_create_page():\n"
            "    client = FakeClient()\n"
            "    await Pages(client).create(title='Plan')\n"
            "    assert client.pages == [Page(title='Plan', slug='plan')]"
        ),
        fix="Delete the test if a public test already covers the behaviour. Otherwise assert behaviour that transforms the input, such as a derived value, a state change at the boundary or a raised error.",
        canonical="Assert behaviour that transforms the input, not the values the test configured",
        smell="The test only proves that a configured value is passed through, so it stays green when the behaviour breaks.",
        no_smell="Identity can be the contract, as for a cache or registry that must return the stored object; keep such a test with a reasoned suppression.",
        repair="Delete the test, or assert behaviour that transforms its input.",
        group_by=("kind",),
        subject="{test}",
        config=("rules", "tests.assertion_helpers", "tests.quality_exclude"),
    )
