from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc


class InlineTestCleanup(Rule):
    activation = POLICIES["tests/inline-cleanup"]
    scope = "test"
    name = "tests/inline-cleanup"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test runs cleanup in the finally block of its own try statement.",
        rationale=(
            "A try/finally in a test body mixes resource lifecycle with the "
            "scenario and can repeat the same cleanup across tests. A yield "
            "fixture or a context manager states the lifecycle once. The rule "
            "reports each test whose own try statement has a finally block that "
            "does something, except when that block contains an assert. Cleanup "
            "that depends on the scenario of one test can be the clearest form, "
            "so the finding is a review. Set repeated_cleanup on the rule entry "
            "to {} to report only modules where at least three tests repeat the "
            "same cleanup, or set min_tests there."
        ),
        bad="def test_upload(tmp_path):\n    server = start_server(tmp_path)\n    try:\n        assert upload(server.url).ok\n    finally:\n        server.stop()",
        good="@pytest.fixture\ndef server(tmp_path):\n    running = start_server(tmp_path)\n    yield running\n    running.stop()\n\ndef test_upload(server):\n    assert upload(server.url).ok",
        fix=(
            "Move the setup and the cleanup into a yield fixture when several "
            "tests share the resource, or into a context manager such as "
            "contextlib.closing. Use monkeypatch to restore attributes and "
            "environment variables. Suppress the finding with the reason where "
            "the cleanup belongs to one scenario only."
        ),
        canonical="Clean up test resources in a yield fixture or a context manager",
        config=(
            "rules",
            "tests.quality_exclude",
            "rules.tests/inline-cleanup.repeated_cleanup.min_tests",
        ),
        smell="The test body carries resource cleanup that hides the scenario and repeats across tests.",
        no_smell="Keep cleanup that belongs to the scenario of this one test; suppress it with that reason.",
        repair="Move the setup and the cleanup into a yield fixture or a context manager.",
        subject="{test}",
    )
