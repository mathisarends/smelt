from __future__ import annotations

import sys
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from pydantic import ConfigDict, TypeAdapter

from smelt.analysis import native
from smelt.analysis.context import AnalysisContext, StartupLoad
from smelt.analysis.contracts import ContractBrief, ResolvedContract
from smelt.analysis.coverage import CoverageIndex
from smelt.analysis.errors import AnalysisError
from smelt.analysis.files import FileIndex
from smelt.config.errors import ConfigError, ConfigIssue
from smelt.diagnostics.violation import Violation

from .analysis import Analysis
from .coverage import effective_coverage
from .git_source import GitSourceStore

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from pydantic import JsonValue

    from smelt.config.loader import LoadedConfig
    from smelt.diagnostics.debt import Debt

_VIOLATIONS_ADAPTER = TypeAdapter(list[Violation], config=ConfigDict(defer_build=True))


@dataclass(frozen=True, slots=True)
class NativeAnalysis:
    analysis: Analysis
    baseline: Debt | None
    digests: Mapping[str, str]
    files: Mapping[str, JsonValue]
    ownership_issues: tuple[ConfigIssue, ...]
    startup_loads: tuple[StartupLoad, ...]


@dataclass(frozen=True, slots=True)
class Baseline:
    repository: Path
    revision: str


@dataclass(frozen=True, slots=True)
class NativeRun:
    select: tuple[str, ...]
    ignore: tuple[str, ...]
    strict_coverage: bool
    configuration_findings: bool
    baseline: Baseline | None = None
    rules: bool = True
    document_targets: tuple[str, ...] = ()


def project_context(
    loaded: LoadedConfig, *, document_targets: tuple[str, ...] = ()
) -> AnalysisContext:
    run = NativeRun(
        select=(),
        ignore=(),
        strict_coverage=False,
        configuration_findings=False,
        rules=False,
        document_targets=document_targets,
    )
    result = analyze(loaded, run)
    ctx = AnalysisContext(loaded.root, loaded.config, store=loaded.source)
    ctx.files = FileIndex.from_inventory(
        loaded.root, loaded.config, result.files, store=loaded.source
    )
    ctx.coverage = CoverageIndex.from_report(result.analysis.coverage.to_json())
    return ctx


def analyze(loaded: LoadedConfig, run: NativeRun) -> NativeAnalysis:
    staged = loaded.source if isinstance(loaded.source, GitSourceStore) else None
    request = {
        "config": str(loaded.path),
        "select": list(run.select),
        "ignore": list(run.ignore),
        "strict_coverage": run.strict_coverage,
        "configuration_findings": run.configuration_findings,
        "index": (
            {"repository": str(staged.repository), "blobs": dict(staged.blobs)}
            if staged
            else None
        ),
        "baseline": (
            {
                "repository": str(run.baseline.repository),
                "revision": run.baseline.revision,
            }
            if run.baseline
            else None
        ),
        "search_path": sys.path,
        "rules": run.rules,
        "document_targets": run.document_targets,
    }
    data: dict[str, Any] = native.request("--internal-check", request)
    if "config" in data:
        raise _config_error(data["config"])
    if "error" in data:
        raise AnalysisError(data["error"])
    facts = data["coverage"]
    startup_loads = tuple(
        StartupLoad(
            load["entry"],
            load["extra"],
            tuple(load["imports"]),
            frozenset(load["modules"]),
        )
        for load in facts.pop("startup_loads", ())
    )
    facts["contracts"] = [
        ContractBrief(
            ResolvedContract(
                entry["name"],
                entry["package"],
                loaded.config.structure.contracts[entry["name"]],
            ),
            missing=tuple(entry["missing"]),
            missing_public=tuple(entry["missing_public"]),
        ).to_json()
        for entry in facts["contracts"]
    ]
    analysis = Analysis(
        tuple(_violations(data["violations"])),
        data["suppressed"],
        data["ignored"],
        effective_coverage(
            loaded.config, facts, include_inventory=True, extensions=loaded.extensions
        ),
        data["modules"],
        tuple(data["paths"]),
        tuple(data.get("configuration_warnings", ())),
    )
    return NativeAnalysis(
        analysis,
        _known(data["baseline"]),
        digests=MappingProxyType(data["digests"]),
        files=MappingProxyType(data["files"]),
        ownership_issues=tuple(
            ConfigIssue(f"architecture.canonical_exports.{symbol}", message)
            for symbol, message in data["ownership_issues"]
        ),
        startup_loads=startup_loads,
    )


def _config_error(error: dict[str, Any]) -> ConfigError:
    issues = [
        ConfigIssue(issue["path"], issue["message"], issue["source"])
        for issue in error["issues"]
    ]
    return ConfigError(issues, error["source"])


def _known(findings: list[dict[str, object]] | None) -> Debt | None:
    if findings is None:
        return None
    from smelt.diagnostics.debt import (  # noqa: PLC0415 -- Only comparisons with a baseline need debt documents.
        Debt,
    )

    lines = [str(finding.pop("snippet")) for finding in findings]
    violations = _violations(findings)
    by_identity = {
        id(violation): line for violation, line in zip(violations, lines, strict=True)
    }
    return Debt.from_violations(
        violations, lambda violation: by_identity[id(violation)]
    )


def _violations(findings: list[dict[str, object]]) -> list[Violation]:
    return _VIOLATIONS_ADAPTER.validate_python(findings) if findings else []
