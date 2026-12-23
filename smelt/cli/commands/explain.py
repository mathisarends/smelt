from __future__ import annotations

import json
from textwrap import indent
from typing import TYPE_CHECKING

from smelt.cli.project_settings import project_settings
from smelt.cli.support import EXIT_OK, CliError, Console
from smelt.config.errors import did_you_mean
from smelt.engine.rules.requirements import version_notes
from smelt.engine.rules.selection import rule_meta
from smelt.engine.rules.settings import rule_usage
from smelt.rules.base import Integration
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import retired_hint

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.diagnostics.report import RuleMeta
    from smelt.engine.rules.settings import (
        RuleSettings,
        RuleStatus,
        RuleUsage,
    )
    from smelt.rules.base import RuleContract, RuleDoc, RuleSet


def explain(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    settings = project_settings(args, cwd, required=False)
    rules = settings.rules if settings else build_rule_set()
    name = args.rule.strip().lower().removesuffix("/")
    family = rules.family_codes(name)
    if family is not None or name in Integration:
        if family is None:
            group = "integration"
            heading = f"{name} [integration]"
            selected = [rule for rule in rules.rules if rule.integration == name]
        else:
            group = "family"
            heading = f"{name} [rule family]\n\nExplore: smelt check --select {name}\n"
            selected = [rule for rule in rules.rules if rule.code in family]
        members = [rule_meta(rule) for rule in selected]
        if args.format == "json":
            entries = [member.to_json() for member in members]
            console.print(json.dumps({group: name, "rules": entries}, indent=2))
        else:
            console.print(heading)
            for member in members:
                console.print(f"  {member.name}  {member.summary}")
        return EXIT_OK
    rule = rules.lookup(args.rule)
    if rule is None:
        msg = f'unknown rule "{args.rule}"{_suggestion(args.rule, rules)}'
        raise CliError(
            f"{msg}; `smelt rules --all` lists them all", option="rule", value=args.rule
        )
    doc = rule.explain()
    meta = rule_meta(rule)
    usage = rule_usage(rule)
    status = settings.status(rule) if settings else None
    notes = version_notes(settings, rule, status)
    if args.format == "json":
        project = settings.project_option(rule) if settings else None
        data = {
            **meta.to_json(),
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
        if notes:
            data["version_notes"] = notes
        console.print(json.dumps(data, indent=2))
        return EXIT_OK
    lines = _rule_lines(rule, settings, usage=usage, status=status, notes=notes)
    if args.verbose:
        lines.extend(_details(doc, usage, meta))
    console.print("\n".join(lines))
    return EXIT_OK


def _details(doc: RuleDoc, usage: RuleUsage, meta: RuleMeta) -> list[str]:
    lines = ["", f"Options:   {', '.join(usage.options) or 'none'}"]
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
    lines.extend(["", f"Docs: {meta.docs_url}"])
    return lines


def _rule_lines(
    rule: RuleContract,
    settings: RuleSettings | None,
    *,
    usage: RuleUsage,
    status: RuleStatus | None,
    notes: list[str],
) -> list[str]:
    doc = rule.explain()
    lines = [rule.name]
    if settings is not None and status is not None:
        origin = settings.status_origin(rule)
        lines.append(f"Status:    {status.summary()} {origin}".rstrip())
        lines.extend(f"Version:   {note}" for note in notes)
        if project := settings.project_option(rule):
            lines.append(
                f"Project:   {project.key} {json.dumps(project.value, ensure_ascii=False)}"
            )
        if status.state == "scoped" or settings.has_package_activation(rule.code):
            lines.append("Scope:     smelt context PATH --guide for local settings")
    else:
        lines.append(f"Default:   {rule.default_severity.value} (catalog)")
    brief = (
        ("Smell", doc.smell or doc.summary),
        ("No smell", doc.no_smell),
        ("Fix", doc.repair or doc.canonical),
    )
    lines.extend(f"{label + ':':<10} {text}" for label, text in brief if text)
    if usage.requires and (status is None or status.state == "needs policy"):
        lines.append(f"Requires:  {usage.requires}")
    elif (
        settings
        and settings.global_value(rule) == "off"
        and status
        and status.state == "off"
    ):
        lines.append("Disabled explicitly. --select respects this setting.")
    else:
        if (status is None or status.state == "off") and not usage.requires:
            lines.append(f"Enable:    {usage.enable}")
        lines.append(f"Findings:  smelt check --select {rule.code}")
    return lines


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
