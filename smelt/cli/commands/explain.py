from __future__ import annotations

import json
from dataclasses import dataclass
from textwrap import indent
from typing import TYPE_CHECKING

from smelt.cli.project_settings import project_settings
from smelt.cli.support import EXIT_OK, CliError, Console
from smelt.config.errors import did_you_mean
from smelt.engine.rules.requirements import version_notes
from smelt.engine.rules.usage import rule_meta, rule_usage
from smelt.rules.base import Integration
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import retired_hint

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.diagnostics.report import RuleMeta
    from smelt.engine.rules.settings import RuleSettings
    from smelt.engine.rules.usage import RuleStatus
    from smelt.rules.base import RuleContract, RuleSet


def explain(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    settings = project_settings(args, cwd, required=False)
    rules = (settings.rules if settings else build_rule_set()).in_domain(args.domain)
    command = f"smelt {args.domain}" if args.domain else "smelt"
    group = _rule_group(args.rule.strip().lower().removesuffix("/"), rules, command)
    if group is not None:
        if args.format == "json":
            console.print(group.document())
        else:
            console.print(group.heading)
            for member in group.members:
                console.print(f"  {member.name}  {member.summary}")
        return EXIT_OK
    rule = rules.lookup(args.rule)
    if rule is None:
        msg = f'unknown rule "{args.rule}"{_suggestion(args.rule, rules)}'
        raise CliError(
            f"{msg}; `{command} rules --all` lists them all",
            option="rule",
            value=args.rule,
        )
    if args.format == "json":
        console.print(_rule_document(rule, settings))
        return EXIT_OK
    lines = _rule_lines(rule, settings)
    if args.verbose:
        lines.extend(_detail_lines(rule))
    console.print("\n".join(lines))
    return EXIT_OK


@dataclass(frozen=True, slots=True)
class _RuleGroup:
    kind: str
    name: str
    heading: str
    members: tuple[RuleMeta, ...]

    def document(self) -> str:
        members = [member.to_json() for member in self.members]
        return json.dumps({self.kind: self.name, "rules": members}, indent=2)


def _rule_group(name: str, rules: RuleSet, command: str) -> _RuleGroup | None:
    family = rules.family_codes(name)
    if family is not None:
        kind = "family"
        heading = f"{name} [rule family]\n\nExplore: {command} check --select {name}\n"
        selected = [rule for rule in rules.rules if rule.code in family]
    elif name in Integration:
        kind = "integration"
        heading = f"{name} [integration]"
        selected = [rule for rule in rules.rules if rule.integration == name]
    else:
        return None
    if not selected and command != "smelt":
        return None
    return _RuleGroup(kind, name, heading, tuple(rule_meta(rule) for rule in selected))


def _rule_document(rule: RuleContract, settings: RuleSettings | None) -> str:
    doc = rule.explain()
    usage = rule_usage(
        rule, legacy=settings is not None and not settings.loaded.uses_rule_options
    )
    status = settings.status(rule) if settings else None
    project = settings.project_option(rule) if settings else None
    document = {
        **rule_meta(rule).to_json(),
        "enable": usage.enable,
        "options": list(usage.options),
        "requires_policy": usage.requires,
        "status": status.to_json() if status else None,
        "status_origin": settings.status_origin(rule) if settings else None,
        "project_options": {project.key: project.value} if project else {},
        "rationale": doc.rationale,
        "bad": doc.bad,
        "good": doc.good,
        "fix": doc.fix,
        "canonical": doc.canonical,
        "smell": doc.smell,
        "no_smell": doc.no_smell,
        "repair": doc.repair,
        "config": list(doc.config),
        "example_language": doc.example_language,
    }
    if notes := version_notes(settings, rule, status):
        document["version_notes"] = notes
    return json.dumps(document, indent=2)


def _detail_lines(rule: RuleContract) -> list[str]:
    doc = rule.explain()
    lines = ["", f"Options:   {', '.join(rule_usage(rule).options) or 'none'}"]
    if doc.repair:
        lines.append(f"Guide:     {doc.canonical}")
    sections = (
        ("Why", doc.rationale),
        ("Bad", doc.bad),
        ("Good", doc.good),
        ("How to fix", doc.fix),
    )
    for title, text in sections:
        if text:
            lines.extend(["", f"{title}:", _indent(text)])
    return [*lines, "", f"Docs: {rule_meta(rule).docs_url}"]


def _rule_lines(rule: RuleContract, settings: RuleSettings | None) -> list[str]:
    doc = rule.explain()
    usage = rule_usage(
        rule, legacy=settings is not None and not settings.loaded.uses_rule_options
    )
    status = settings.status(rule) if settings else None
    lines = [rule.name]
    if settings is not None and status is not None:
        origin = settings.status_origin(rule)
        lines.append(f"Status:    {status.state} {origin}".rstrip())
        lines.extend(
            f"Version:   {note}" for note in version_notes(settings, rule, status)
        )
        if project := settings.project_option(rule):
            lines.append(
                f"Project:   {project.key} {json.dumps(project.value, ensure_ascii=False)}"
            )
        if status.state == "scoped" or settings.has_package_activation(rule.code):
            lines.append("Scope:     smelt context PATH --guide for local settings")
    brief = (
        ("Smell", doc.smell or doc.summary),
        ("No smell", doc.no_smell),
        ("Fix", doc.repair or doc.canonical),
    )
    lines.extend(f"{label + ':':<10} {text}" for label, text in brief if text)
    if usage.requires and (status is None or status.state == "needs policy"):
        lines.append(f"Requires:  {usage.requires}")
    elif _disabled_explicitly(rule, settings, status):
        lines.append("Disabled explicitly. --select respects this setting.")
    elif rule.code == "meta/unused-suppression":
        lines.append("Findings:  smelt check")
        lines.append(f"Inline:    smelt check --select {rule.code}")
    else:
        if (status is None or status.state == "off") and not usage.requires:
            lines.append(f"Enable:    {usage.enable}")
        lines.append(f"Findings:  smelt check --select {rule.code}")
    return lines


def _disabled_explicitly(
    rule: RuleContract, settings: RuleSettings | None, status: RuleStatus | None
) -> bool:
    if not settings or settings.global_value(rule) != "off":
        return False
    return bool(status and status.state == "off")


def _suggestion(raw: str, rules: RuleSet) -> str:
    codes = {rule.name: rule.code for rule in rules.rules}
    if retired := retired_hint(raw.strip(), codes):
        return retired
    wanted = raw.strip().upper()
    if not wanted[:1].isalpha() or not wanted[-1:].isdigit():
        return did_you_mean(raw.strip(), codes)
    close = [
        r.code
        for r in rules.rules
        if len(r.code) == len(wanted)
        and sum(a != b for a, b in zip(r.code, wanted, strict=True)) == 1
    ]
    return f' (did you mean "{close[0]}"?)' if len(close) == 1 else ""


def _indent(text: str) -> str:
    return indent(text.removesuffix("\n"), "  ")
