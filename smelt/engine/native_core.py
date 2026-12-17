"""The analysis of a check in the native core.

The core discovers, parses and judges the project itself and returns the
findings with the coverage facts a report needs. It also checks the staged Git
index and a base revision, which it writes to a temporary directory.
"""

from __future__ import annotations

import sys
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from pydantic import TypeAdapter

from smelt.analysis import native
from smelt.analysis.context import AnalysisContext
from smelt.analysis.contracts import ResolvedContract, describe_contract
from smelt.analysis.coverage import CoverageIndex
from smelt.analysis.errors import AnalysisError
from smelt.analysis.files import FileIndex
from smelt.config.errors import ConfigError, ConfigIssue
from smelt.diagnostics.debt import Debt
from smelt.diagnostics.violation import Violation
from smelt.engine.analysis import Analysis
from smelt.engine.coverage import effective_coverage
from smelt.engine.git_source import GitSourceStore

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from smelt.config.loader import LoadedConfig

_VIOLATIONS = TypeAdapter(list[Violation])


@dataclass(frozen=True, slots=True)
class NativeAnalysis:
    analysis: Analysis
    # The findings the base revision already had, when the run compares with one.
    baseline: Debt | None
    # The SHA-256 of each text a fixable finding was found in, by path.
    digests: Mapping[str, str]
    # The sources, packages and tests the core discovered.
    files: Mapping[str, Any]
    # Each failed `architecture.canonical_exports` declaration, with why.
    ownership_issues: tuple[ConfigIssue, ...]
    # The first-party modules each optional-import entry loads at startup.
    startup_loads: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True, slots=True)
class Baseline:
    """The commit a `--changed` check compares with."""

    repository: Path
    revision: str


@dataclass(frozen=True, slots=True)
class NativeRun:
    """What one check asks of the core; `select` and `ignore` hold qualified rule names."""

    select: tuple[str, ...]
    ignore: tuple[str, ...]
    strict_coverage: bool
    # Judge the configuration itself (meta/missing-rule-policy, meta/uncovered-package-facade); a scoped run does not.
    configuration_findings: bool
    baseline: Baseline | None = None
    # Without rules, the core only describes the files and their coverage.
    rules: bool = True


def project_context(loaded: LoadedConfig) -> AnalysisContext:
    """The project's files and policy coverage as the core finds them, without rules."""
    run = NativeRun(
        select=(),
        ignore=(),
        strict_coverage=False,
        configuration_findings=False,
        rules=False,
    )
    result = analyze(loaded, run)
    ctx = AnalysisContext(loaded.root, loaded.config, store=loaded.source)
    ctx.files = FileIndex.from_inventory(
        loaded.root, loaded.config, result.files, store=loaded.source
    )
    ctx.coverage = CoverageIndex.from_report(result.analysis.coverage)
    return ctx


def analyze(loaded: LoadedConfig, run: NativeRun) -> NativeAnalysis:
    """The findings of one check and the coverage its report describes.

    The core reads the configuration from
    its file, or from the staged index when `loaded` came from there; the loaded
    one completes the contracts the core resolved and describes the policy of
    the coverage. With a baseline, the core also checks that commit with the
    same configuration.
    """
    staged = loaded.source if isinstance(loaded.source, GitSourceStore) else None
    request = {
        "config": str(loaded.path),
        "project_rules": [asdict(rule) for rule in loaded.project_rules],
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
        # Installed packages are found where this interpreter imports them from.
        "search_path": sys.path,
        "rules": run.rules,
    }
    data = native.request("--internal-check", request)
    if "config" in data:
        raise _config_error(data["config"])
    if "error" in data:
        raise AnalysisError(data["error"])
    facts = data["coverage"]
    startup_loads = tuple(facts.pop("startup_loads", []))
    facts["contracts"] = [
        describe_contract(
            ResolvedContract(
                entry["name"],
                entry["package"],
                loaded.config.structure.contracts[entry["name"]],
            ),
            missing=entry["missing"],
            missing_public=entry["missing_public"],
        )
        for entry in facts["contracts"]
    ]
    analysis = Analysis(
        _VIOLATIONS.validate_python(data["violations"]),
        data["suppressed"],
        data["ignored"],
        effective_coverage(
            loaded.config,
            facts,
            include_inventory=True,
            project_rules=loaded.project_rules,
        ),
        data["modules"],
        data["paths"],
        data.get("configuration_warnings", []),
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
    """The configuration error the core reported, as the config loader raises it."""
    issues = [
        ConfigIssue(issue["path"], issue["message"], issue["source"])
        for issue in error["issues"]
    ]
    return ConfigError(issues, error["source"])


def _known(findings: list[dict[str, object]] | None) -> Debt | None:
    """The baseline findings as debt, fingerprinted by the lines the core read."""
    if findings is None:
        return None
    lines = [str(finding.pop("snippet")) for finding in findings]
    violations = _VIOLATIONS.validate_python(findings)
    by_identity = {
        id(violation): line for violation, line in zip(violations, lines, strict=True)
    }
    return Debt.from_violations(
        violations, lambda violation: by_identity[id(violation)]
    )
