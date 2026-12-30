from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class NondeterministicTestData(Rule):
    scope = "test"
    name = "tests/nondeterministic-data"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary=(
            "A test module calls a known random or time-derived data generator, "
            "or reads the wall clock."
        ),
        rationale=(
            "Fixed IDs, values and instants keep ordinary test setup reproducible "
            "and make failures easier to replay. Tests that read the real clock "
            "also fail around midnight, month ends and DST changes. The rule "
            "reports direct calls of uuid1, uuid4, os.urandom, secrets and common "
            "module-level random functions, and wall-clock reads such as "
            "datetime.now and time.time. Clock reads under freezegun, "
            "time_machine or pytest-freezer are not reported, and neither are "
            "time.monotonic, time.perf_counter and seeded Random instances. The "
            "rule cannot tell whether randomness or the clock is the behavior "
            "under test."
        ),
        bad=(
            "from datetime import datetime, timedelta\n\n"
            "def test_expired():\n"
            "    lease = Lease(expires_at=datetime.now() - timedelta(seconds=1))\n"
            "    assert lease.expired(now=datetime.now())"
        ),
        good=(
            "from datetime import UTC, datetime, timedelta\n\n"
            "NOW = datetime(2026, 1, 1, tzinfo=UTC)\n\n"
            "def test_expired():\n"
            "    lease = Lease(expires_at=NOW - timedelta(seconds=1))\n"
            "    assert lease.expired(now=NOW)"
        ),
        fix=(
            "Use fixed inputs such as UUID(int=1), or a local random.Random(seed) "
            "when generated variation matters. Pass a fixed instant such as "
            "datetime(2026, 1, 1, tzinfo=UTC) or an injected clock instead of "
            "reading the clock. Keep tests of randomness and clock adapters with "
            "a reasoned suppression."
        ),
        canonical=(
            "Use fixed test data such as UUID(int=1) and fixed instants, "
            "not random values or the wall clock"
        ),
        config=("rules", "tests.quality_exclude"),
    )
