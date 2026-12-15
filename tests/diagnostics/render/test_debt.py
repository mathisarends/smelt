from smelt.diagnostics.debt import DebtEntry
from smelt.diagnostics.render.debt import render_debt_changes, render_rule_counts
from smelt.diagnostics.violation import Severity, Violation


def _finding(rule: str, path: str | None) -> Violation:
    return Violation(
        code=rule, rule=rule, severity=Severity.ERROR, message="", path=path
    )


def _entry(rule: str, path: str | None) -> DebtEntry:
    return DebtEntry(f"{rule}:{path}", rule, path, "")


class TestDebtChanges:
    def test_new_findings_and_resolved_entries_are_listed_by_rule_and_path(
        self,
    ) -> None:
        new = [
            _finding("architecture/forbidden-layer-dependency", "app/b.py"),
            _finding("architecture/forbidden-layer-dependency", "app/b.py"),
            _finding("architecture/import-cycle", None),
        ]
        resolved = [_entry("complexity/excess-positional-parameters", "app/a.py")]

        assert render_debt_changes(new, resolved) == [
            "  + architecture/forbidden-layer-dependency app/b.py (2)",
            "  + architecture/import-cycle <project>",
            "  - complexity/excess-positional-parameters app/a.py",
        ]

    def test_an_unchanged_baseline_says_so(self) -> None:
        assert render_debt_changes([], []) == ["  No new or resolved entries."]


class TestRuleCounts:
    def test_a_first_baseline_counts_its_findings_by_rule(self) -> None:
        findings = [
            _finding("complexity/excess-positional-parameters", "app/a.py"),
            _finding("architecture/forbidden-layer-dependency", "app/b.py"),
            _finding("complexity/excess-positional-parameters", "app/c.py"),
        ]

        assert render_rule_counts(findings) == [
            "  1 architecture/forbidden-layer-dependency",
            "  2 complexity/excess-positional-parameters",
        ]
