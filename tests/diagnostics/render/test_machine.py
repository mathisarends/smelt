from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from smelt.diagnostics.coverage import CoverageReport
from smelt.diagnostics.render.machine import render_github, render_json, render_sarif

if TYPE_CHECKING:
    from smelt.diagnostics.report import Report


def _loads(text: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(text)
    return document


class TestJson:
    def test_document_shape(self, report: Report) -> None:
        document = _loads(render_json(report))

        assert document["schema_version"] == 3
        assert document["status"] == "failed"
        assert document["summary"] == {
            "errors": 1,
            "warnings": 1,
            "hints": 1,
            "modules": 4,
            "suppressed": 1,
            "ignored": 0,
            "in_debt": 2,
        }
        assert [v["rule"] for v in document["violations"]] == [
            "architecture/forbidden-layer-dependency",
            "layout/role-file",
            "architecture/unclassified-module",
        ]

    def test_violation_fields(self, report: Report) -> None:
        first = _loads(render_json(report))["violations"][0]

        assert first == {
            "id": report.violations[0].finding_id,
            "rule": "architecture/forbidden-layer-dependency",
            "severity": "error",
            "category": "architecture",
            "message": "domain must not import infrastructure",
            "path": "gw/features/voice/domain/calls.py",
            "line": 1,
            "column": 1,
            "end_line": 1,
            "end_column": 40,
            "feature": "voice",
            "layer": "domain",
            "member": None,
            "source_module": "gw.features.voice.domain.calls",
            "target_module": "gw.features.voice.infra.sql",
            "edge": "voice.domain -> voice.infra",
            "import_chain": [
                {
                    "importer": "gw.features.voice.domain.calls",
                    "imported": "gw.features.voice.infra.sql",
                    "line": 1,
                }
            ],
            "expected": {"may_depend_on": []},
            "hint": "Depend on a port instead.",
            "fix": None,
            "docs_url": "https://example.test/rules/architecture/forbidden-layer-dependency",
        }

    def test_clean_report_passes(self, clean_report: Report) -> None:
        document = _loads(render_json(clean_report))

        assert document["status"] == "passed"
        assert document["violations"] == []

    def test_policy_details_are_explicit_and_usage_limits_are_shared(
        self, report: Report
    ) -> None:
        coverage = {
            "policy_hash": "sha256:policy",
            "complete": False,
            "counts": {"uncovered": 2},
            "overrides": [{"expected_order": list(range(1000))}],
            "inventory": [{"path": "app/a.py"}],
        }
        report = replace(report, coverage=CoverageReport(coverage))
        scope = {"unassessed_consumers": ["external consumers"]}
        report = replace(
            report,
            violations=tuple(
                [replace(v, expected={"usage_scope": scope}) for v in report.violations]
            ),
        )
        compact = _loads(render_json(report))
        detailed = _loads(render_json(report, show_coverage=True))

        assert compact["coverage"] == {
            "policy_hash": "sha256:policy",
            "complete": False,
            "counts": {"uncovered": 2},
        }
        assert detailed["coverage"] == coverage
        assert compact["usage_scopes"] == [scope]
        assert all(
            v["expected"] == {"usage_scope_index": 0} for v in compact["violations"]
        )
        assert all(v.expected == {"usage_scope": scope} for v in report.violations)
        assert _loads(render_sarif(report, "0.2.0"))["runs"][0]["properties"][
            "usageScopes"
        ] == [scope]
        assert render_github(report).count("Usage limits:") == 1


class TestSarif:
    def test_driver_lists_the_rules(self, report: Report) -> None:
        driver = _loads(render_sarif(report, "0.1.0"))["runs"][0]["tool"]["driver"]

        assert driver["name"] == "smelt"
        assert driver["version"] == "0.1.0"
        assert [rule["id"] for rule in driver["rules"]] == [
            "architecture/forbidden-layer-dependency",
            "layout/role-file",
        ]
        assert driver["rules"][1]["properties"] == {"category": "layout"}

    def test_result_carries_location_and_hint(self, report: Report) -> None:
        results = _loads(render_sarif(report, "0.1.0"))["runs"][0]["results"]

        assert results[0] == {
            "ruleId": "architecture/forbidden-layer-dependency",
            "level": "error",
            "message": {
                "text": "domain must not import infrastructure\nDepend on a port instead."
            },
            "ruleIndex": 0,
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {
                            "uri": "gw/features/voice/domain/calls.py"
                        },
                        "region": {
                            "startLine": 1,
                            "startColumn": 1,
                            "endLine": 1,
                            "endColumn": 40,
                        },
                    }
                }
            ],
        }

    def test_hint_severity_becomes_a_note(self, report: Report) -> None:
        results = _loads(render_sarif(report, "0.1.0"))["runs"][0]["results"]

        assert results[2]["level"] == "note"
        assert "ruleIndex" not in results[2]
        assert results[2]["locations"] == [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": "gw/features/voice/infra/"}
                }
            }
        ]


class TestGithub:
    def test_annotations_and_summary(self, report: Report) -> None:
        lines = render_github(report).splitlines()

        assert lines[0] == (
            "::error file=gw/features/voice/domain/calls.py,line=1,col=1,"
            "endLine=1,endColumn=40,title=architecture/forbidden-layer-dependency::"
            "domain must not import infrastructure%0AHint: Depend on a port instead."
        )
        assert lines[2].startswith("::notice file=gw/features/voice/infra/,")
        assert lines[3] == "smelt: 1 errors, 1 warnings, 1 hints, 4 modules"

    def test_properties_are_escaped(self, report: Report) -> None:
        assert "title=layout/role-file::" in render_github(report)
