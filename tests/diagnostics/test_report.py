import pytest

from smelt.diagnostics.coverage import CoverageReport
from smelt.diagnostics.report import ConfigurationDiagnostic, Report
from smelt.diagnostics.violation import Violation


def _report(violations: int = 0, diagnostics: int = 0) -> Report:
    return Report(
        violations=tuple(
            Violation("layout/role-file", "layout/role-file", "misplaced")
            for _ in range(violations)
        ),
        modules=1,
        categories=(),
        configuration_diagnostics=tuple(
            ConfigurationDiagnostic("smelt.yml", "rules", "renamed")
            for _ in range(diagnostics)
        ),
    )


@pytest.mark.parametrize(
    ("report", "status"),
    [
        (_report(), "passed"),
        (_report(1), "failed"),
        (_report(diagnostics=1), "failed"),
        (_report(2, 1), "failed"),
    ],
    ids=["empty", "violation", "configuration", "both"],
)
def test_any_finding_fails_the_check(report: Report, status: str) -> None:
    assert report.status == status


def test_the_summary_counts_configuration_diagnostics_with_the_findings() -> None:
    assert _report(2, 1).summary.to_json() == {
        "findings": 3,
        "modules": 1,
        "suppressed": 0,
        "ignored": 0,
        "in_debt": 0,
    }


@pytest.mark.parametrize(
    ("scope", "coverage", "expected"),
    [
        (("libs/core",), CoverageReport({"scope": "workspace"}), True),
        ((), CoverageReport({"scope": "workspace"}), False),
        (("libs/core",), None, False),
    ],
    ids=["scoped-check", "full-check", "no-coverage"],
)
def test_only_a_scoped_check_reports_workspace_totals(
    scope: tuple[str, ...], coverage: CoverageReport | None, expected: bool
) -> None:
    report = Report(
        violations=(), modules=1, categories=(), scope=scope, coverage=coverage
    )

    assert report.workspace_totals is expected
