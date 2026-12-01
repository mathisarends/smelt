from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import Rule, RuleDoc


class InlineTestCleanup(Rule):
    scope = "test"
    code = "TST018"
    name = "tests/inline-cleanup"
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test runs cleanup in the finally block of its own try statement.",
        rationale="A try/finally in a test body mixes resource lifecycle with the scenario: the action and its assertions move one level in, and every test that needs the same resource repeats the block. A yield fixture or a context manager states the lifecycle once and also cleans up when the setup itself fails halfway. This opt-in hint reports each test function with a try statement whose finally block does something, once per test at the first such statement. A finally block that asserts is part of the scenario and is not reported, nor are blocks that only pass, try statements inside nested functions or classes, fixtures and helper functions. Cleanup that depends on the scenario of one test can be the clearest form, so the finding is a review.",
        bad="def test_upload(tmp_path):\n    server = start_server(tmp_path)\n    try:\n        assert upload(server.url).ok\n    finally:\n        server.stop()",
        good="@pytest.fixture\ndef server(tmp_path):\n    running = start_server(tmp_path)\n    yield running\n    running.stop()\n\ndef test_upload(server):\n    assert upload(server.url).ok",
        fix="Move the setup and the cleanup into a yield fixture when several tests share the resource, or into a context manager such as contextlib.closing, ExitStack or the resource's own with support. Use monkeypatch to restore attributes and environment variables. Keep the block where the cleanup belongs to one scenario only, and suppress that finding with the reason.",
        canonical="Clean up test resources in a yield fixture or a context manager",
        config=("rules", "tests.quality_exclude"),
        smell="The test body carries resource cleanup that hides the scenario and repeats across tests.",
        no_smell="Keep cleanup that belongs to the scenario of this one test; suppress it with that reason.",
        repair="Move the setup and the cleanup into a yield fixture or a context manager.",
        subject="{test}",
    )
