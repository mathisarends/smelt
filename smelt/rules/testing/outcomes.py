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
            "A test that merely calls production code can pass when its result is "
            "wrong. The rule reports a test without a recognized check: an "
            "assert, a pytest or unittest assertion, a mock assertion method, a "
            "bounded wait for an event or a helper listed in "
            "tests.assertion_helpers. It also follows one direct call to a helper "
            "in the same file. Imported helpers, fixtures and callbacks are not "
            "followed, so list an imported assertion helper in the configuration. "
            "The rule neither proves that assertions execute nor judges their "
            "strength."
        ),
        bad="def test_deactivate():\n    deactivate_user(1)",
        good="def test_deactivate():\n    user = deactivate_user(1)\n    assert user.status == 'inactive'",
        fix=(
            "Assert a concrete result or observable state, check the expected "
            "exception or warning, or configure a known assertion helper. Use a "
            "reasoned exception for deliberate smoke tests. Do not add a "
            "meaningless assertion to silence the finding. helper_review in the "
            "finding says why a called helper gave no evidence."
        ),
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
            "Assertions confined to a loop over a result never execute if the "
            "result is empty. A positive all(...) assertion also accepts an empty "
            "collection. The rule reports a test when all its recognized checks "
            "have such a shape, or sit in an if or match that can skip them all. "
            "One additional independent check keeps the test, and so do branches "
            "that check something in every case. The rule does not prove whether "
            "a collection can be empty, so it can flag intentional universal "
            "properties."
        ),
        bad="def test_codegen():\n    for name, content in generate().items():\n        assert committed[name] == content",
        good="def test_codegen():\n    assert generate() == independently_loaded_committed_files()",
        fix=(
            "Compare the complete result with an independent expectation, check "
            "expected presence before universal checks or assert the expected "
            "condition before checking its fields."
        ),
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
            "A test that expects exactly what it configured stays green when the "
            "behaviour breaks; only broken wiring turns it red. The rule reports "
            "a test when every outcome check compares a result with a mock's "
            "configured return value or reads back a keyword argument from the "
            "project class it constructed. One independent check keeps the test. "
            "None, booleans, zero and empty literals are too common to count as "
            "echoes. Tests named for acceptance, with accept, allow, valid, "
            "permit or tolerate in the name, may read back constructor arguments. "
            "Values configured in fixtures and helpers are not seen."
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
        fix=(
            "Delete the test if a public test already covers the behaviour. "
            "Otherwise assert behaviour that transforms the input, such as a "
            "derived value, a state change at the boundary or a raised error."
        ),
        canonical="Assert behaviour that transforms the input, not the values the test configured",
        smell="The test only proves that a configured value is passed through, so it stays green when the behaviour breaks.",
        no_smell="Identity can be the contract, as for a cache or registry that must return the stored object; keep such a test with a reasoned suppression.",
        repair="Delete the test, or assert behaviour that transforms its input.",
        group_by=("kind",),
        subject="{test}",
        config=("rules", "tests.assertion_helpers", "tests.quality_exclude"),
    )
