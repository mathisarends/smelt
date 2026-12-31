from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from smelt.analysis import AnalysisError
from smelt.analysis.context import AnalysisContext
from smelt.analysis.python_version import PythonVersion

if TYPE_CHECKING:
    from smelt.analysis.python_version import PythonTarget
    from smelt.rules.base import RuleContract

    from .settings import RuleSettings
    from .usage import RuleStatus

_COPY = "pydantic/prefer-copy-replace"
_FORBIDDEN = "typing/forbidden-future-annotations"
_REDUNDANT = "typing/redundant-future-annotations"
_PYDANTIC = "2.10"


@dataclass(frozen=True, slots=True)
class _PythonGate:
    required: PythonVersion
    needs_declaration: bool = True

    def reason(self, target: PythonTarget) -> str | None:
        minimum = target.minimum
        if minimum is None and not self.needs_declaration:
            return None
        if minimum is not None and minimum >= self.required:
            return None
        declared = str(minimum) if minimum else "unknown"
        if target.source == "project.python_version":
            declared += " from project.python_version"
        return f"needs Python {self.required}+, minimum is {declared}"


_STR_ENUM = _PythonGate(PythonVersion(3, 11), needs_declaration=False)
_PEP_695 = _PythonGate(PythonVersion(3, 12))
_DEFERRED = PythonVersion(3, 14)
_GATES = {
    "idioms/prefer-match-type-dispatch": _PythonGate(
        PythonVersion(3, 10), needs_declaration=False
    ),
    "modeling/prefer-str-enum-alias": _STR_ENUM,
    "modeling/prefer-str-enum-discriminator": _STR_ENUM,
    "modeling/prefer-str-enum-dispatch": _STR_ENUM,
    "typing/prefer-inline-type-parameters": _PEP_695,
    "typing/prefer-type-statement": _PEP_695,
    _COPY: _PythonGate(PythonVersion(3, 13)),
    _FORBIDDEN: _PythonGate(_DEFERRED),
}


def version_notes(
    settings: RuleSettings | None, rule: RuleContract, status: RuleStatus | None
) -> list[str]:
    if settings is None or status is None or status.state not in {"on", "scoped"}:
        return []
    if rule.code not in _GATES and rule.code != _REDUNDANT:
        return []
    loaded = settings.loaded
    ctx = AnalysisContext(loaded.root, loaded.config, store=loaded.source)
    try:
        targets = _targets(settings, rule, ctx)
    except AnalysisError as exc:
        return [f"cannot determine target versions: {exc}"]
    notes = []
    for source, target in sorted(targets.items()):
        if reason := _quiet_reason(rule.code, target):
            notes.append(f"quiet in {source}: {reason}")
        elif rule.code == _COPY and (repair := _copy_requirement(ctx, source)):
            notes.append(f"fix in {source}: needs Pydantic {_PYDANTIC}+, {repair}")
    return notes


def _targets(
    settings: RuleSettings, rule: RuleContract, ctx: AnalysisContext
) -> dict[str, PythonTarget]:
    targets = {}
    for file in ctx.files.sources.values():
        if not settings.enabled(rule, ctx, file.module, path=file.path):
            continue
        if not _depends_on_target(ctx, rule.code, file.module):
            continue
        target = ctx.resolve_python_target(file.absolute)
        declared = ctx.resolve_python_target.declared_for_path(file.absolute)
        source = (
            declared.source or ctx.workspace.member_for_path(file.path) or "project"
        )
        targets[source] = target
    if (
        not ctx.files.sources
        and settings.global_value(rule) not in {None, "off"}
        and _depends_on_target(ctx, rule.code, "")
    ):
        source = ctx.resolve_python_target.declared_for_path(None).source or "project"
        targets[source] = ctx.resolve_python_target()
    return targets


def _depends_on_target(ctx: AnalysisContext, code: str, module: str) -> bool:
    if code not in {_FORBIDDEN, _REDUNDANT}:
        return True
    policy = ctx.contracts.policy_for(module, "future_annotations")
    return policy is not None and policy.spec.future_annotations == "when-needed"


def _quiet_reason(code: str, target: PythonTarget) -> str | None:
    if code == _REDUNDANT:
        if target.minimum is not None and target.minimum >= _DEFERRED:
            return f"handled by {_FORBIDDEN} on Python 3.14+"
        return None
    reason = _GATES[code].reason(target)
    if code == _FORBIDDEN and reason:
        return f"{reason} with future_annotations: when-needed"
    return reason


def _copy_requirement(ctx: AnalysisContext, source: str) -> str | None:
    declared = ctx.resolve_python_target.dependency_floor(source, "pydantic")
    if declared is None:
        return "minimum is unknown"
    if declared.at_least(_PYDANTIC):
        return None
    return f"declared {declared.declaration}"
