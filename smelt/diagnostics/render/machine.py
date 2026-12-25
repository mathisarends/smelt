from __future__ import annotations

import json
import posixpath
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from smelt.diagnostics.groups import group_findings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from smelt.config.documents import JsonObject
    from smelt.diagnostics.report import Report
    from smelt.diagnostics.violation import Violation


_JSON_SCHEMA_VERSION = 4
_SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
_TOOL_URI = "https://github.com/mathisarends/smelt"


def render_json(report: Report, *, show_coverage: bool = False) -> str:
    coverage = (
        report.coverage.to_json(detailed=show_coverage) if report.coverage else None
    )
    violations = [v.to_json() for v in report.violations]
    usage_scopes = _usage_scopes(report.violations)
    for violation in violations:
        expected = violation.get("expected")
        if expected and "usage_scope" in expected:
            scope = expected.pop("usage_scope")
            expected["usage_scope_index"] = usage_scopes.index(scope)
    report_scope = {
        "mode": report.comparison.mode if report.comparison else "full",
        "paths": list(report.scope),
        "files": report.checked_files,
        "rules": [rule.code for rule in report.rules],
    }
    if report.workspace_totals:
        report_scope["totals"] = "workspace"
    if report.skipped:
        report_scope["not_evaluated"] = {
            "rule": report.skipped.rule,
            "reason": report.skipped.reason,
        }
    document = {
        "schema_version": _JSON_SCHEMA_VERSION,
        "status": report.status,
        "summary": report.summary.to_json(),
        "scope": report_scope,
        "comparison": report.comparison.to_json() if report.comparison else None,
        "coverage": coverage,
        "project": report.project.to_json() if report.project else None,
        "violations": violations,
        "configuration_diagnostics": [
            diagnostic.to_json() for diagnostic in report.configuration_diagnostics
        ],
        "groups": [group.to_json() for group in group_findings(report.violations)],
    }
    if usage_scopes:
        document["usage_scopes"] = usage_scopes
    if report.fixes is not None:
        document["fixes"] = report.fixes.to_json()
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def render_error_json(
    kind: str,
    message: str,
    *,
    invalid_input: Mapping[str, str] | None = None,
    config: Mapping[str, Any] | None = None,
) -> str:
    document = {
        "schema_version": _JSON_SCHEMA_VERSION,
        "status": "error",
        "error": {
            "kind": kind,
            "message": message,
            "input": dict(invalid_input) if invalid_input is not None else None,
            "config": dict(config) if config is not None else None,
        },
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def render_sarif(report: Report, version: str) -> str:
    rules = [
        {
            "id": meta.code,
            "name": meta.name,
            "shortDescription": {"text": meta.summary},
            "helpUri": meta.docs_url,
            "properties": {"category": meta.category.value},
        }
        for meta in report.rules
    ]
    index = {meta.code: i for i, meta in enumerate(report.rules)}
    prefix = report.repository_prefix
    results = [_sarif_result(v, index, prefix) for v in report.violations]
    document = {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "smelt",
                        "version": version,
                        "informationUri": _TOOL_URI,
                        "rules": rules,
                    }
                },
                "results": results,
                "invocations": [
                    {
                        "executionSuccessful": True,
                        "toolConfigurationNotifications": [
                            {
                                "level": "error",
                                "message": {
                                    "text": f"{diagnostic.key}: {diagnostic.message}"
                                },
                                "locations": [
                                    {
                                        "physicalLocation": {
                                            "artifactLocation": {
                                                "uri": quote(
                                                    posixpath.join(
                                                        prefix, diagnostic.path
                                                    ),
                                                    safe="/",
                                                )
                                            }
                                        }
                                    }
                                ],
                            }
                            for diagnostic in report.configuration_diagnostics
                        ],
                    }
                ],
                "properties": _sarif_properties(report),
            }
        ],
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def render_github(report: Report) -> str:
    prefix = report.repository_prefix
    lines = [github_annotation(v, prefix) for v in report.violations]
    lines.extend(
        f"::error file={_escape_property(posixpath.join(prefix, diagnostic.path))},title=Smelt configuration::{_escape_data(f'{diagnostic.key}: {diagnostic.message}')}"
        for diagnostic in report.configuration_diagnostics
    )
    summary = report.summary
    if any(violation.usage_limited for violation in report.violations):
        lines.append(
            "Usage limits: excluded files, unselected packages and external/dynamic consumers were not assessed; review them before renaming."
        )
    lines.append(f"smelt: {summary.findings} findings, {summary.modules} modules")
    return "\n".join(lines) + "\n"


def relocate_github_files(output: str, source: str, destination: str) -> str:
    if source == destination:
        return output
    target = f"file={_escape_property(destination)}"
    for prefix in dict.fromkeys((_escape_property(source), source)):
        output = output.replace(f"file={prefix}", target)
    return output


def github_annotation(violation: Violation, prefix: str = "") -> str:
    properties: list[str] = []
    if violation.path:
        properties.append(
            f"file={_escape_property(posixpath.join(prefix, violation.path))}"
        )
    if violation.line:
        properties.append(f"line={violation.line}")
    if violation.column:
        properties.append(f"col={violation.column}")
    if violation.end_line:
        properties.append(f"endLine={violation.end_line}")
    if violation.end_column:
        properties.append(f"endColumn={violation.end_column}")
    properties.append(f"title={_escape_property(violation.rule)}")
    message = violation.message
    if violation.hint:
        message += f"\nRepair: {violation.hint}"
    return f"::error {','.join(properties)}::{_escape_data(message)}"


def _sarif_properties(report: Report) -> JsonObject:
    properties: JsonObject = {
        "mode": report.comparison.mode if report.comparison else "full",
        "comparison": report.comparison.to_json() if report.comparison else None,
        "policyHash": report.coverage.policy_hash if report.coverage else None,
    }
    if scopes := _usage_scopes(report.violations):
        properties["usageScopes"] = [*scopes]
    if report.fixes is not None:
        properties["fixes"] = report.fixes.to_json()
    properties["project"] = report.project.to_json() if report.project else None
    return properties


def _sarif_result(
    violation: Violation, index: dict[str, int], prefix: str = ""
) -> JsonObject:
    text = violation.message
    if violation.hint:
        text += f"\n{violation.hint}"
    result: JsonObject = {
        "ruleId": violation.code,
        "level": "error",
        "message": {"text": text},
    }
    if violation.code in index:
        result["ruleIndex"] = index[violation.code]
    if violation.path:
        region: JsonObject = {}
        if violation.line:
            region["startLine"] = violation.line
            if violation.column:
                region["startColumn"] = violation.column
            if violation.end_line:
                region["endLine"] = violation.end_line
            if violation.end_column:
                region["endColumn"] = violation.end_column
        location: JsonObject = {
            "artifactLocation": {
                "uri": quote(posixpath.join(prefix, violation.path), safe="/")
            }
        }
        if region:
            location["region"] = region
        result["locations"] = [{"physicalLocation": location}]
    return result


def _usage_scopes(violations: Sequence[Violation]) -> list[JsonObject]:
    scopes: list[JsonObject] = []
    for violation in violations:
        scope = (violation.expected or {}).get("usage_scope")
        if isinstance(scope, dict) and scope not in scopes:
            scopes.append(scope)
    return scopes


def _escape_property(value: str) -> str:
    return _escape_data(value).replace(":", "%3A").replace(",", "%2C")


def _escape_data(value: str) -> str:
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
