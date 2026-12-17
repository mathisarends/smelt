from dataclasses import replace

import pytest

from smelt.diagnostics.violation import (
    Category,
    ImportLink,
    Severity,
    Violation,
    docs_url,
)

FINDING = Violation(
    code="layout/role-file",
    rule="layout/role-file",
    severity=Severity.WARNING,
    message="Order lives in another module",
    path="app/order.py",
    line=3,
)


def test_severities_are_ordered_from_hint_to_error() -> None:
    assert sorted(Severity, key=lambda severity: severity.rank) == [
        Severity.HINT,
        Severity.WARNING,
        Severity.ERROR,
    ]
    assert Severity.ERROR.at_least(Severity.WARNING)
    assert Severity.HINT.at_least(Severity.HINT)
    assert not Severity.HINT.at_least(Severity.WARNING)


def test_the_id_survives_a_new_severity_but_not_a_move() -> None:
    assert FINDING.with_severity(Severity.ERROR).finding_id == FINDING.finding_id
    assert replace(FINDING, line=4).finding_id != FINDING.finding_id


def test_findings_sort_by_place_and_then_rule() -> None:
    project = replace(FINDING, path=None, line=None)
    later = replace(FINDING, line=10)
    other = replace(FINDING, code="api/deep-reexport")

    ordered = sorted([later, FINDING, other, project], key=Violation.sort_key)

    assert ordered == [project, other, FINDING, later]


def test_json_shows_the_import_chain_only_for_import_findings() -> None:
    link = ImportLink("app.domain", "app.infra", 2)

    assert "import_chain" not in FINDING.to_json()
    assert replace(FINDING, import_chain=(link,)).to_json()["import_chain"] == [
        {"importer": "app.domain", "imported": "app.infra", "line": 2}
    ]


@pytest.mark.parametrize(
    ("category", "page"),
    [
        (Category.LAYOUT, "docs/rules/layout/role-file.md"),
        (Category.PROJECT, "docs/project-rules.md"),
    ],
)
def test_project_rules_share_one_documentation_page(
    category: Category, page: str
) -> None:
    assert docs_url("layout/role-file", category).endswith(f"/{page}")
