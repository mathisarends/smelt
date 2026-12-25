from dataclasses import replace

from smelt.diagnostics.violation import (
    ImportLink,
    Violation,
)

FINDING = Violation(
    code="layout/role-file",
    rule="layout/role-file",
    message="Order lives in another module",
    path="app/order.py",
    line=3,
)


def test_repair_text_does_not_assign_a_severity() -> None:
    finding = replace(FINDING, hint="Move Order to the domain package")

    assert "severity" not in finding.to_json()
    assert finding.to_json()["hint"] == finding.hint


def test_the_id_survives_new_repair_text_but_not_a_move() -> None:
    assert replace(FINDING, hint="Move Order").finding_id == FINDING.finding_id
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
