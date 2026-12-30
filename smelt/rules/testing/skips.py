from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category
from smelt.rules.base import Rule, RuleDoc


class MissingSkipReason(Rule):
    scope = "test"
    name = "tests/missing-skip-reason"
    code = name
    category = Category.TESTS
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test is skipped, expected to fail or rerun without a tracked reason.",
        rationale=(
            "Switching a failing test off is quicker than fixing it, and without "
            "a trace of why, the skip stays long after its cause is gone. The "
            "rule reports skip, xfail and flaky markers and calls of pytest and "
            "unittest. An environment limit, such as skipif with a runtime "
            "condition or a strict xfail, only needs a non-empty reason. Every "
            "other one needs a reason that references an issue or a link, in its "
            "reason argument or in a comment on its line or directly above. "
            "pytest.importorskip is a dependency check and is not reported."
        ),
        bad=(
            "import pytest\n\n"
            "@pytest.mark.skip\n"
            "def test_sync(): ...\n\n"
            "@pytest.mark.flaky(reruns=3)\n"
            "def test_stream(): ..."
        ),
        good=(
            "import sys\n\nimport pytest\n\n"
            '@pytest.mark.skip(reason="#123: the sync API returns stale pages")\n'
            "def test_sync(): ...\n\n"
            '@pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX signals")\n'
            "def test_signals(): ..."
        ),
        fix=(
            "Fix the test where possible. Otherwise give a quarantine a tracked "
            'reason such as reason="#123: <why>", and name the environment limit '
            "in the reason of a conditional skip. Set reason_pattern on the rule "
            "entry to your tracker's references, for example 'PROJ-\\d+'."
        ),
        canonical="Give every skip, xfail and rerun marker a reason that references an issue",
        config=(
            "rules",
            "rules.tests/missing-skip-reason.reason_pattern",
            "tests.quality_exclude",
        ),
    )
