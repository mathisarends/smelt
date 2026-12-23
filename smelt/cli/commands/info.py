from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING, Any

from smelt.analysis.context import AnalysisContext
from smelt.analysis.files import FileIndex
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config import ConfigError, discover_config
from smelt.config.errors import did_you_mean
from smelt.diagnostics.violation import Category
from smelt.engine.check import CheckOptions, run_check
from smelt.engine.effective_policy import (
    declared_origins,
    dump_yaml,
    effective_policy,
)
from smelt.engine.rules.selection import rule_meta
from smelt.engine.rules.settings import (
    RuleSettings,
    RuleStatus,
    catalog_status,
    rule_usage,
)
from smelt.engine.schema import config_json_schema
from smelt.rules.base import Integration
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import retired_hint

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

    from smelt.config.loader import LoadedConfig
    from smelt.diagnostics.report import RuleMeta
    from smelt.engine.rules.settings import ProjectOption, RuleUsage
    from smelt.rules.base import RuleContract, RuleSet


def explain(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    settings = _project_settings(args, cwd, required=False)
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
    project = settings.project_option(rule) if settings else None
    if args.format == "json":
        data = {
            **meta.to_json(),
            "enable": usage.enable,
            "options": list(usage.options),
            "requires_policy": usage.requires,
            "status": _status_json(status) if status else None,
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
        console.print(json.dumps(data, indent=2))
        return EXIT_OK
    lines = _rule_lines(rule, settings, usage=usage, status=status, project=project)
    if args.verbose:
        lines.extend(["", f"Options:   {', '.join(usage.options) or 'none'}"])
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
    console.print("\n".join(lines))
    return EXIT_OK


def rules(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    if args.counts and not args.unconfigured:
        raise CliError("--counts requires --unconfigured", option="--counts")
    settings = _project_settings(args, cwd, required=args.unconfigured)
    rule_set = settings.rules if settings else build_rule_set()
    selected = list(rule_set.rules)
    unused: set[str] = set()
    if args.integrations:
        selected = [rule for rule in selected if rule.integration is not None]
    elif args.unconfigured and settings is not None:
        undecided = settings.unconfigured_codes()
        selected = [rule for rule in selected if rule.code in undecided]
        unused = _unused_integrations(settings.loaded, selected)
        if args.format != "json" or not args.counts:
            selected = [rule for rule in selected if rule.code not in unused]
    elif not args.all and args.format == "text":
        undecided = (
            settings.unconfigured_codes()
            if settings
            else {rule.code for rule in selected}
        )
        selected = [
            rule
            for rule in selected
            if rule.integration is None or rule.code not in undecided
        ]
    statuses = {
        rule.code: settings.status(rule) if settings else catalog_status(rule)
        for rule in selected
    }
    if args.format == "text" and not (
        args.all or args.unconfigured or args.integrations
    ):
        families = {rule.category for rule in selected}
        _print_families(console, statuses, settings, families=families)
        return EXIT_OK
    metas = [rule_meta(rule) for rule in selected]
    counts = (
        _finding_counts(
            settings.loaded,
            {
                code
                for code, status in statuses.items()
                if status.state != "needs policy"
            },
        )
        if args.counts and settings is not None
        else None
    )
    if args.format == "json":
        entries = []
        for meta in metas:
            entry = meta.to_json()
            entry.update(_status_json(statuses[meta.code]))
            if counts is not None:
                entry["findings"] = counts.get(meta.code)
                if meta.integration is not None:
                    entry["framework_imported"] = meta.code not in unused
            entries.append(entry)
        console.print(json.dumps(entries, indent=2))
        return EXIT_OK
    if counts is not None and settings is not None:
        _print_queue(console, metas, counts)
        return EXIT_OK
    _print_listing(
        console,
        metas,
        statuses,
        integrations=args.integrations,
        source=settings.source if settings else None,
    )
    return EXIT_OK


def config_show(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    try:
        settings = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
        if loaded.config.members or args.sources:
            settings.validate_packages(
                AnalysisContext(loaded.root, loaded.config, store=loaded.source)
            )
    except ConfigError as exc:
        explained = loaded.explain_error(exc)
        if explained is exc:
            raise
        raise explained from exc
    policy = effective_policy(settings)
    data: dict[str, Any] = dict(policy.config)
    text = policy.to_yaml()
    if args.sources:
        config = loaded.config
        data = {
            "config": data,
            "sources": [path.as_posix() for path in loaded.inputs],
            "origins": declared_origins(loaded, policy.rule_sources),
            "rule_selectors": settings.selector_rules,
            "rule_sources": {
                name: origin.to_json() for name, origin in policy.rule_sources.items()
            },
            "dropped_entries": [item.to_json() for item in policy.dropped_entries],
        }
        if config.project.workspace == "uv":
            data["workspace_members"] = {
                path: member.model_dump(mode="json", by_alias=True, exclude_unset=True)
                for path, member in config.members.items()
            }
        if loaded.warnings:
            data["warnings"] = [str(issue) for issue in loaded.warnings]
        text = dump_yaml(data)
    if args.format == "json":
        console.print(json.dumps(data, indent=2))
    else:
        console.print(f"# resolved from {loaded.path.as_posix()}")
        console.print(text, end="")
    return EXIT_OK


def config_schema(args: argparse.Namespace, console: Console, cwd: Path) -> int:  # noqa: ARG001 -- Every command handler has this signature.
    console.print(json.dumps(config_json_schema(), indent=2))
    return EXIT_OK


def _rule_lines(
    rule: RuleContract,
    settings: RuleSettings | None,
    *,
    usage: RuleUsage,
    status: RuleStatus | None,
    project: ProjectOption | None,
) -> list[str]:
    doc = rule.explain()
    lines = [rule.name]
    if settings is not None and status is not None:
        origin = settings.status_origin(rule)
        lines.append(f"Status:    {_status_text(status)} {origin}".rstrip())
        if project:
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


_FAMILIES = {
    Category.ARCHITECTURE: "Layer boundaries, imports and cycles",
    Category.API: "Package exports and public entry points",
    Category.LAYOUT: "File names, imports and definition order",
    Category.VISIBILITY: "Private names and their callers",
    Category.MODELING: "Domain types, records, enums and exceptions",
    Category.TYPING: "Annotations and type contracts",
    Category.COMPLEXITY: "Control flow, signatures and duplication",
    Category.IDIOMS: "Redundant or ambiguous expressions",
    Category.DISHKA: "Dependency providers",
    Category.FASTAPI: "Route contracts and routers",
    Category.FASTAPI_CANON: "Router and contract separation",
    Category.PYDANTIC: "Models, settings and secrets",
    Category.TESTS: "Test layout, isolation and assertions",
    Category.DOCS: "Document and instruction budgets",
    Category.META: "Policy gaps, suppressions and debt",
    Category.PROJECT: "Project conventions declared in extensions",
}


_STATUS_LEGEND = (
    ("on", "  on: runs project-wide at the shown severity"),
    (
        "scoped",
        "  scoped: runs only where a style override or workspace member enables it",
    ),
    ("off", "  off: not enabled; add it under rules: (catalog severity shown)"),
    (
        "needs policy",
        "  needs policy: declare the policy it needs first; `smelt explain CODE` names it",
    ),
)


def _print_listing(
    console: Console,
    metas: list[RuleMeta],
    statuses: dict[str, RuleStatus],
    *,
    integrations: bool,
    source: str | None,
) -> None:
    width = max((len(meta.name) for meta in metas), default=0)
    console.print(f"  {'rule':<{width}} {'status':<12} severity")
    groups = (
        [item.value for item in Integration]
        if integrations
        else [family.value for family in Category]
    )
    for group in groups:
        members = [
            meta
            for meta in metas
            if (meta.integration if integrations else meta.category) == group
        ]
        if not members:
            continue
        console.print(f"{group}:")
        for meta in members:
            status = statuses[meta.code]
            severity = status.severity or meta.default_severity.value
            console.print(f"  {meta.name:<{width}} {status.state:<12} {severity}")
    states = {status.state for status in statuses.values()}
    scope = f"in {source}" if source else "without a smelt.yml"
    legend = [text for state, text in _STATUS_LEGEND if state in states]
    if legend:
        console.print(f"\nstatus {scope}:\n" + "\n".join(legend))


def _print_families(
    console: Console,
    statuses: dict[str, RuleStatus],
    settings: RuleSettings | None,
    *,
    families: set[Category],
) -> None:
    for family in Category:
        if family not in families:
            continue
        console.print(f"{family.value:<14} {_FAMILIES[family]}")
    counts = Counter(status.state for status in statuses.values())
    source = settings.source if settings else "catalog defaults"
    console.print(
        f"\n{source} · {len(statuses)} rules · {counts['on']} active · "
        f"{counts['scoped']} scoped · {counts['off']} off · {counts['needs policy']} need policy"
    )
    console.print(
        "smelt explain FAMILY · smelt rules --integrations · smelt rules --all"
    )


def _project_settings(
    args: argparse.Namespace, cwd: Path, *, required: bool
) -> RuleSettings | None:
    config = getattr(args, "config", None)
    if not required and config is None and discover_config(cwd) is None:
        return None
    try:
        loaded = load_project_config(config, cwd)
        return RuleSettings(build_rule_set(loaded), loaded)
    except (ConfigError, CliError):
        if required:
            raise
        return None


def _unused_integrations(
    loaded: LoadedConfig, rules: Sequence[RuleContract]
) -> set[str]:
    if not any(rule.integration for rule in rules):
        return set()
    files = FileIndex.discover(
        loaded.root, loaded.config, store=loaded.source, include_imports=True
    )
    return {
        rule.code
        for rule in rules
        if rule.integration is not None
        and rule.import_roots.isdisjoint(
            files.import_roots[getattr(rule, "scope", "source")]
        )
    }


def _finding_counts(loaded: LoadedConfig, codes: set[str]) -> dict[str, int]:
    if not codes:
        return {}
    outcome = run_check(
        loaded, CheckOptions(select=tuple(sorted(codes)), use_debt=False)
    )
    found = Counter(v.code for v in outcome.unfiltered if v.code in codes)
    return {code: found[code] for code in codes}


def _print_queue(
    console: Console, metas: list[RuleMeta], findings: dict[str, int]
) -> None:
    ready = sorted(
        (meta for meta in metas if meta.code in findings),
        key=lambda meta: (findings[meta.code], meta.code),
    )
    width = max((len(meta.name) for meta in ready), default=0)
    console.print(f"  {'findings':>8}  {'rule':<{width}} severity")
    for meta in ready:
        console.print(
            f"  {findings[meta.code]:>8}  {meta.name:<{width}} "
            f"{meta.default_severity.value}"
        )
    waiting = [meta for meta in metas if meta.code not in findings]
    if waiting:
        console.print(
            "\nneeds policy (declare the policy it needs first; "
            "`smelt explain CODE` names it): "
            + ", ".join(meta.name for meta in waiting)
        )
    clean = sum(findings[meta.code] == 0 for meta in ready)
    console.print(
        f"\n{clean} of {len(ready)} rules have no findings and can be enabled as they are. "
        "Review one with `smelt check --select RULE`. "
        "Counts include hints and ignore recorded debt."
    )


def _status_text(status: RuleStatus) -> str:
    return f"{status.state} ({status.severity})" if status.severity else status.state


def _status_json(status: RuleStatus) -> dict[str, str | None]:
    return {"status": status.state, "severity": status.severity}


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
    return "\n".join(f"  {line}" if line else "" for line in text.splitlines())
