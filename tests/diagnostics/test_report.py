import pytest

from smelt.diagnostics.coverage import CoverageReport
from smelt.diagnostics.report import ConfigurationDiagnostic, Report
from smelt.diagnostics.violation import Severity, Violation


def _report(
    *severities: Severity,
    diagnostics: tuple[Severity, ...] = (),
    fail_on: Severity = Severity.ERROR,
) -> Report:
    return Report(
        violations=tuple(
            Violation("layout/role-file", "layout/role-file", severity, "misplaced")
            for severity in severities
        ),
        modules=1,
        categories=(),
        fail_on=fail_on,
        configuration_diagnostics=tuple(
            ConfigurationDiagnostic("smelt.yml", "rules", "renamed", severity)
            for severity in diagnostics
        ),
    )


@pytest.mark.parametrize(
    ("report", "status"),
    [
        (_report(), "passed"),
        (_report(Severity.WARNING, Severity.HINT), "passed"),
        (_report(Severity.ERROR), "failed"),
        (_report(Severity.WARNING, fail_on=Severity.WARNING), "failed"),
        (
            _report(diagnostics=(Severity.WARNING,), fail_on=Severity.WARNING),
            "failed",
        ),
    ],
    ids=["empty", "below-threshold", "error", "lower-threshold", "configuration"],
)
def test_findings_at_the_threshold_fail_the_check(report: Report, status: str) -> None:
    assert report.status == status


def test_the_summary_counts_configuration_diagnostics_with_the_findings() -> None:
    summary = _report(
        Severity.ERROR, Severity.WARNING, diagnostics=(Severity.WARNING,)
    ).summary_json()

    assert (summary["errors"], summary["warnings"], summary["hints"]) == (1, 2, 0)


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
