from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category, Severity, Violation

type LineReader = Callable[[str, int], str]


@dataclass(frozen=True, slots=True)
class ConfigurationDiagnostic:
    path: str
    key: str
    message: str
    severity: Severity = Severity.WARNING

    def to_json(self) -> dict[str, str]:
        return {
            "path": self.path,
            "key": self.key,
            "message": self.message,
            "severity": self.severity.value,
        }


@dataclass(frozen=True, slots=True)
class SkippedRule:
    rule: str
    reason: Literal["disabled", "ignored", "missing_policy"]


@dataclass(frozen=True, slots=True)
class RuleActivation:
    mode: str
    description: str

    def to_json(self) -> dict[str, str]:
        return {"mode": self.mode, "description": self.description}


@dataclass(frozen=True, slots=True)
class RuleMeta:
    code: str
    name: str
    category: Category
    default_severity: Severity
    enabled_by_default: bool
    summary: str
    docs_url: str
    activation: RuleActivation
    requires: tuple[str, ...] = ()
    config: tuple[str, ...] = ()
    scope: str = "source"
    fix: FixAvailability = FixAvailability.NONE
    integration: str | None = None
    import_roots: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "category": self.category.value,
            "default_severity": self.default_severity.value,
            "enabled_by_default": self.enabled_by_default,
            "summary": self.summary,
            "docs_url": self.docs_url,
            "requires": list(self.requires),
            "config": list(self.config),
            "activation": self.activation.to_json(),
            "scope": self.scope,
            "fix": self.fix.value,
        }
        if self.integration is not None:
            data["integration"] = self.integration
            data["import_roots"] = list(self.import_roots)
        return data


@dataclass(slots=True)
class Report:
    violations: list[Violation]
    modules: int
    categories: list[Category]
    rules: list[RuleMeta] = field(default_factory=list)
    skipped: SkippedRule | None = None
    fail_on: Severity = Severity.ERROR
    suppressed: int = 0
    ignored: int = 0
    in_debt: int = 0
    scope: tuple[str, ...] = ()
    checked_files: int = 0
    comparison: Mapping[str, Any] | None = None
    coverage: Mapping[str, Any] | None = None
    project: Mapping[str, str] | None = None
    fixes: Mapping[str, Any] | None = None
    configuration_diagnostics: list[ConfigurationDiagnostic] = field(
        default_factory=list
    )

    def count(self, severity: Severity) -> int:
        return sum(1 for v in self.violations if v.severity is severity) + sum(
            1
            for diagnostic in self.configuration_diagnostics
            if diagnostic.severity is severity
        )

    @property
    def workspace_totals(self) -> bool:
        return bool(
            self.scope and self.coverage and self.coverage.get("scope") == "workspace"
        )

    @property
    def failed(self) -> bool:
        return any(v.severity.at_least(self.fail_on) for v in self.violations) or any(
            diagnostic.severity.at_least(self.fail_on)
            for diagnostic in self.configuration_diagnostics
        )

    @property
    def status(self) -> str:
        return "failed" if self.failed else "passed"

    def summary_json(self) -> dict[str, int]:
        return {
            "errors": self.count(Severity.ERROR),
            "warnings": self.count(Severity.WARNING),
            "hints": self.count(Severity.HINT),
            "modules": self.modules,
            "suppressed": self.suppressed,
            "ignored": self.ignored,
            "in_debt": self.in_debt,
        }
