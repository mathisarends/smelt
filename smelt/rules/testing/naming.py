from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.analysis.context import Index
from smelt.diagnostics.violation import Category, Severity
from smelt.rules.activation import POLICIES
from smelt.rules.base import Rule, RuleDoc

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.rules.base import GuideTarget


class TestNameConvention(Rule):
    scope = "test"
    activation = POLICIES["tests/name-convention"]
    name = "tests/name-convention"
    code = name
    category = Category.TESTS
    default_severity = Severity.HINT
    requires = frozenset({Index.TESTS})
    doc = RuleDoc(
        summary="A test name matches a pattern the project forbids.",
        rationale=(
            "Someone who reads test_issue_42_example in a CI log has to find the old discussion to learn what failed. "
            "A name that states the outcome needs no lookup. "
            "Projects differ here, and some number their regression tests on purpose, so Smelt ships no pattern. "
            "rules.tests/name-convention.forbidden_patterns lists Rust regular expressions, each starting with ^. "
            "The check compares them with the function or method name of every recognized test, without the module, class or case ID, "
            "and reports a definition once, with the first configured pattern that matches from the start of its name. "
            "Fixtures, helpers and nested functions are not tests and stay out. Test-quality exclusions apply. "
            "The check cannot tell whether another name is meaningful or whether the test proves what its name says."
        ),
        bad=(
            "# rules: {tests/name-convention: {forbidden_patterns: ['^test_issue_[0-9]+_']}}\n"
            "def test_issue_42_example():\n"
            '    assert PurePosixPath("bundle.tar.gz").suffix == ".gz"'
        ),
        good=(
            "def test_suffix_returns_only_the_last_extension():\n"
            '    assert PurePosixPath("bundle.tar.gz").suffix == ".gz"'
        ),
        fix=(
            "Read the assertions and name the observable outcome and relevant condition. "
            "Preserve external references to the pytest node ID: before renaming, search CI files, test selectors and tracked documents for the old name. "
            "Keep the ticket reference in the commit message or the pull request. No test is renamed automatically."
        ),
        canonical="Name each test after its observable outcome and the relevant condition",
        config=(
            "rules",
            "rules.tests/name-convention.forbidden_patterns",
            "tests.quality_exclude",
        ),
        smell="The name points at a ticket or a list number, and only the assertions say what is checked.",
        no_smell="A suite that follows a numbered specification may keep its numbers; leave that form out of forbidden_patterns.",
        repair="Read the assertions and name the observable outcome and relevant condition. Preserve external references to the pytest node ID.",
        group_by=("pattern",),
        subject="{test}",
    )

    def guide(self, ctx: AnalysisContext, target: GuideTarget) -> str | None:
        del target
        patterns = ctx.config.tests.forbidden_name_patterns
        if not patterns:
            return None
        return f"{self.doc.canonical}; no test name may match {' or '.join(patterns)}"
