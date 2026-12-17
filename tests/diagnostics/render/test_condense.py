from __future__ import annotations

from dataclasses import replace

from smelt.diagnostics.render.condense import condense_coverage, condense_import_order
from smelt.diagnostics.violation import Severity
from tests.diagnostics.render.conftest import HINT_VIOLATION, ROLE_VIOLATION

UNCOVERED = replace(
    HINT_VIOLATION,
    code="architecture/uncovered-source",
    rule="architecture/uncovered-source",
    severity=Severity.ERROR,
    message="no policy covers this file",
)
ORDERING = replace(
    ROLE_VIOLATION,
    code="layout/definition-order",
    rule="layout/definition-order",
    path="app/__init__.py",
    message="imports appear after later definition groups",
    expected={"scope": "module"},
)


class TestCoverage:
    def test_uncovered_files_collapse_into_their_common_directory(self) -> None:
        findings = [
            replace(UNCOVERED, path="app/billing/a.py"),
            replace(UNCOVERED, path="app/billing/sub/b.py"),
        ]

        (grouped,) = condense_coverage(findings)

        assert grouped.path == "app/billing"
        assert grouped.message.startswith(
            "2 source files have incomplete policy coverage"
        )

    def test_unclassified_modules_collapse_into_their_common_directory(self) -> None:
        findings = [
            replace(HINT_VIOLATION, path="gw/a/x.py"),
            replace(HINT_VIOLATION, path="gw/b/y.py"),
        ]

        (grouped,) = condense_coverage(findings)

        assert grouped.path == "gw"
        assert grouped.message.startswith("2 modules have no architecture")

    def test_a_single_finding_and_other_rules_stay_as_they_are(self) -> None:
        findings = [ROLE_VIOLATION, UNCOVERED]

        assert condense_coverage(findings) == findings

    def test_findings_with_different_hints_stay_apart(self) -> None:
        findings = [
            replace(UNCOVERED, path="app/a.py", hint="Add a layer."),
            replace(UNCOVERED, path="app/b.py", hint="Exclude it."),
        ]

        assert condense_coverage(findings) == findings


class TestImportOrder:
    def test_related_import_ordering_findings_share_one_display(self) -> None:
        findings = [replace(ORDERING, line=line) for line in (2, 3, 4)]

        (merged,) = condense_import_order(findings)

        assert merged.message == (
            "imports appear after later definition groups (lines 2, 3, 4)"
        )

    def test_class_scope_findings_stay_apart(self) -> None:
        findings = [
            replace(ORDERING, line=line, expected={"scope": "class"}) for line in (2, 3)
        ]

        assert condense_import_order(findings) == findings

    def test_findings_in_different_files_stay_apart(self) -> None:
        findings = [ORDERING, replace(ORDERING, path="app/other.py", line=5)]

        assert condense_import_order(findings) == findings
