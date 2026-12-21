from __future__ import annotations

import textwrap
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from smelt.diagnostics.violation import Severity
from smelt.engine.briefing import (
    Target,
    TargetKind,
    coverage_brief,
    governing_view,
    resolve_target,
    target_info,
)
from smelt.engine.document_context import DocumentContext
from smelt.engine.policy_briefs import rules_for_test_file
from smelt.engine.rule_settings import RuleSettings
from smelt.rules.base import GuideTarget
from smelt.rules.registry import build_rule_set
from smelt.rules.testing.location import mirror_path

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.config.loader import LoadedConfig
    from smelt.rules.base import RuleContract

_WIDTH = 88
_SECTIONS = (
    (Severity.ERROR, "Required"),
    (Severity.WARNING, "Expected"),
    (Severity.HINT, "Review (hints; check whether they apply)"),
)


@dataclass(frozen=True, slots=True)
class GuideEntry:
    code: str
    name: str
    family: str
    severity: Severity
    instruction: str
    tests: bool = False
    before_edit: bool = False

    @property
    def applies_to(self) -> str:
        if self.family == "docs":
            return "document"
        return "tests" if self.tests else "source"

    def to_json(self) -> dict[str, Any]:
        return {
            "rule": self.name,
            "family": self.family,
            "severity": self.severity.value,
            "applies_to": self.applies_to,
            "instruction": self.instruction,
        }


@dataclass(frozen=True, slots=True)
class Guide:
    target: Target
    layer: str | None
    test_path: str | None
    entries: tuple[GuideEntry, ...]
    placement: str = ""

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "target": {
                "kind": self.target.kind,
                "feature": self.target.feature,
                "module": self.target.module,
                "path": self.target.path,
                "planned": self.target.planned,
            },
            "layer": self.layer,
            "test_path": self.test_path,
            "rules": [entry.to_json() for entry in self.entries],
        }
        if self.target.document is not None:
            data["document"] = asdict(self.target.document)
        return data


def resolve_guide_target(ctx: AnalysisContext, raw: str | None) -> Target:
    path = (raw or "").strip("/")
    if (
        path.endswith(".md")
        and (document := DocumentContext.for_path(ctx, path)) is not None
    ):
        return Target(
            TargetKind.DOCUMENT, path=path, planned=document.planned, document=document
        )
    if ctx.files.is_test_path(path):
        return Target(
            TargetKind.TEST, path=path, planned=not ctx.store.exists(ctx.root / path)
        )
    return resolve_target(ctx, raw)


def build_guide(
    ctx: AnalysisContext,
    target: Target,
    loaded: LoadedConfig,
    *,
    settings: RuleSettings | None = None,
) -> Guide:
    ctx, _ = governing_view(ctx, target)
    info = target_info(ctx.model, target)
    settings = settings or RuleSettings(build_rule_set(loaded, lazy=True), loaded)
    rules = settings.rules
    if target.document is not None:
        document_rules = [
            rule for rule in rules.rules if target.document.applies(rule.name)
        ]
        applicable = _entries(
            ctx,
            settings,
            rules=document_rules,
            target=GuideTarget("", target.path),
            document=target.document,
        )
        return Guide(target, None, None, tuple(applicable), target.document.summary())
    test_path = (
        target.path if target.kind is TargetKind.TEST else _mirrored_test(ctx, target)
    )
    entries: list[GuideEntry] = []
    if target.kind is not TargetKind.TEST:
        module = target.module or _feature_package(ctx, target)
        excluded = (
            {"test"} if target.kind is TargetKind.PROJECT else {"test", "project"}
        )
        source_rules = [rule for rule in rules.rules if _scope(rule) not in excluded]
        entries.extend(
            _entries(
                ctx,
                settings,
                rules=source_rules,
                target=GuideTarget(module or "", target.path, info),
            )
        )
    test_rules = (
        rules_for_test_file(ctx, rules, test_path)
        if target.kind is TargetKind.TEST and test_path
        else [rule for rule in rules.rules if _scope(rule) == "test"]
    )
    entries.extend(
        _entries(
            ctx,
            settings,
            rules=test_rules,
            target=GuideTarget("", test_path),
        )
    )
    placement = ""
    if target.kind is TargetKind.MODULE:
        coverage = coverage_brief(ctx, target, info=info)
        placement = coverage.get("policy_status") or coverage.get("status", "")
        if placement in ("excluded", "uncovered", "unclassified"):
            placement += (
                f" · {coverage.get('reason') or 'Review placement with --verbose'}"
            )
    return Guide(
        target, info.layer if info else None, test_path, tuple(entries), placement
    )


def render_guides(guides: list[Guide], *, full: bool) -> str:
    if full and len(guides) == 1:
        return _full_guide(guides[0])
    lines: list[str] = []
    owners: dict[GuideEntry, list[int]] = {}
    for index, guide in enumerate(guides, 1):
        prefix = f"[{index}] " if len(guides) > 1 else ""
        lines.append(prefix + _summary(guide))
        for entry in guide.entries:
            if full or entry.before_edit:
                owners.setdefault(entry, []).append(index)
    groups: dict[tuple[int, ...], list[GuideEntry]] = {}
    for entry, targets in owners.items():
        groups.setdefault(tuple(targets), []).append(entry)
    for indices in sorted(groups, key=lambda group: (-len(group), group)):
        if len(guides) > 1:
            label = "All targets"
            if len(indices) < len(guides):
                noun = "Target" if len(indices) == 1 else "Targets"
                label = f"{noun} " + ", ".join(map(str, indices))
            lines.extend(("", label))
        lines.extend(_instructions(groups[indices], full=full))
    if not full:
        lines.extend(
            (
                "",
                "--guide lists all instructions · --verbose shows architecture and findings",
            )
        )
    return "\n".join(lines) + "\n"


def _summary(guide: Guide) -> str:
    target = guide.target
    label = target.path or target.feature or "project"
    parts = [label + (" [planned]" if target.planned else "")]
    if guide.layer:
        parts.append(f"layer {guide.layer}")
    if guide.placement:
        parts.append(guide.placement)
    if guide.test_path and target.kind is not TargetKind.TEST:
        parts.append(f"tests {guide.test_path}")
    total = len(guide.entries)
    parts.append(f"{total} rule" if total == 1 else f"{total} rules")
    return " · ".join(parts)


def _instructions(entries: list[GuideEntry], *, full: bool) -> list[str]:
    source = [entry for entry in entries if not entry.tests]
    tests = [entry for entry in entries if entry.tests]
    lines = _section_lines(source, full=full)
    if tests:
        lines.extend(("", "Tests"))
        lines.extend(_section_lines(tests, full=full))
    return lines


def _full_guide(guide: Guide) -> str:
    lines = [_heading(guide)]
    if guide.target.document is not None:
        lines.append(guide.placement)
    if guide.layer:
        lines.append(f"Layer: {guide.layer}")
    source = [entry for entry in guide.entries if not entry.tests]
    tests = [entry for entry in guide.entries if entry.tests]
    lines.extend(_section_lines(source))
    if tests and guide.target.kind is not TargetKind.TEST:
        title = f"Tests ({guide.test_path})" if guide.test_path else "Tests"
        lines.extend(("", title))
    lines.extend(_section_lines(tests))
    if not guide.entries:
        lines.extend(("", "No rules are active for this target."))
    return "\n".join(lines) + "\n"


def _entries(
    ctx: AnalysisContext,
    settings: RuleSettings,
    *,
    rules: list[RuleContract],
    target: GuideTarget,
    document: DocumentContext | None = None,
) -> list[GuideEntry]:
    found: list[GuideEntry] = []
    test_file = not target.module and ctx.files.is_test_path(target.path)
    for rule in rules:
        decision = settings.decision(rule, ctx, target.module or None, path=target.path)
        if decision.severity is None:
            continue
        instruction = rule.guide(ctx, target)
        if instruction is None:
            continue
        if document is not None:
            instruction = document.instruction(rule.name, instruction)
        found.append(
            GuideEntry(
                code=rule.code,
                name=rule.name,
                family=rule.category.value,
                severity=decision.severity,
                instruction=instruction,
                tests=test_file or _scope(rule) == "test",
                before_edit=document is not None
                or rule.before_edit
                or (test_file and _scope(rule) != "test"),
            )
        )
    return found


def _section_lines(entries: list[GuideEntry], *, full: bool = True) -> list[str]:
    lines: list[str] = []
    for severity, title in _SECTIONS:
        matching = sorted(
            (entry for entry in entries if entry.severity is severity),
            key=lambda entry: entry.code,
        )
        if not matching:
            continue
        lines.extend(("", f"{title}:"))
        for entry in matching:
            lines.extend(
                textwrap.wrap(
                    entry.instruction,
                    _WIDTH,
                    initial_indent=f"  {entry.code}  "
                    if full or entry.family == "docs"
                    else "  ",
                    subsequent_indent=" " * (10 if full else 4),
                    break_on_hyphens=False,
                )
            )
    return lines


def _heading(guide: Guide) -> str:
    target = guide.target
    planned = " [planned]" if target.planned else ""
    match target.kind:
        case TargetKind.PROJECT:
            return "Guide: project"
        case TargetKind.FEATURE:
            return f"Guide: feature {target.feature}"
        case TargetKind.DOCUMENT:
            return f"Guide: document {target.path}{planned}"
        case TargetKind.TEST:
            return f"Guide: test {target.path}{planned}"
        case _:
            return f"Guide: {target.module} ({target.path}){planned}"


def _mirrored_test(ctx: AnalysisContext, target: Target) -> str | None:
    if ctx.config.tests.layout != "mirror" or target.kind is not TargetKind.MODULE:
        return None
    if target.module is None or target.path is None:
        return None
    if PurePosixPath(target.path).name == "__init__.py":
        return None
    return mirror_path(ctx, target.module)


def _feature_package(ctx: AnalysisContext, target: Target) -> str | None:
    if target.feature is None:
        return None
    return ctx.model.feature_package_for(target.feature)


def _scope(rule: RuleContract) -> str:
    return getattr(rule, "scope", "source")
