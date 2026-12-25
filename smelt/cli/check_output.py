from __future__ import annotations

from typing import TYPE_CHECKING

from smelt import __version__
from smelt.diagnostics.render.coverage import render_ignore_usage
from smelt.diagnostics.render.machine import render_github, render_json, render_sarif
from smelt.diagnostics.render.rule_view import RuleBrief, render_rule_view
from smelt.diagnostics.render.text import render_concise, render_text
from smelt.engine.rules.settings import RuleSettings, rule_usage
from smelt.engine.snippets import line_reader

from .support import use_color

if TYPE_CHECKING:
    import argparse

    from smelt.config import LoadedConfig
    from smelt.engine.check import CheckOptions, CheckOutcome

    from .support import Console


def print_report(
    args: argparse.Namespace,
    console: Console,
    outcome: CheckOutcome,
    *,
    loaded: LoadedConfig,
    options: CheckOptions,
) -> None:
    report = outcome.report
    match args.format:
        case "json":
            console.print(render_json(report, show_coverage=args.show_coverage), end="")
        case "sarif":
            console.print(render_sarif(report, __version__), end="")
        case "github":
            console.print(render_github(report), end="")
        case "concise":
            console.print(
                render_concise(
                    report,
                    show_hints=args.show_hints or args.verbose or options.changed,
                    statistics=args.statistics,
                    by=args.by,
                    verbose=args.verbose,
                ),
                end="",
            )
        case _:
            _print_text(args, console, outcome, loaded=loaded, options=options)


def _print_text(
    args: argparse.Namespace,
    console: Console,
    outcome: CheckOutcome,
    *,
    loaded: LoadedConfig,
    options: CheckOptions,
) -> None:
    report = outcome.report
    read_line = line_reader(outcome.context)
    brief = _rule_brief(args, outcome, loaded, select=options.select)
    if brief is not None:
        text = render_rule_view(report, brief, read_line)
    else:
        text = render_text(
            report,
            read_line,
            color=use_color(console.out, disabled=args.no_color),
            compact=args.format is None and not args.verbose and not args.show_coverage,
            show_hints=args.show_hints or args.verbose or options.changed,
            statistics=args.statistics,
            by=args.by,
            verbose=args.verbose,
        )
    console.print(text, end="")
    if args.show_coverage or args.verbose:
        console.print(render_ignore_usage(report.coverage), end="")
    if args.show_coverage and report.coverage:
        console.print("Coverage inventory:")
        for entry in report.coverage.inventory:
            console.print(f"  {entry.status}: {entry.path} — {entry.reason}")


def _rule_brief(
    args: argparse.Namespace,
    outcome: CheckOutcome,
    loaded: LoadedConfig,
    *,
    select: tuple[str, ...],
) -> RuleBrief | None:
    if args.statistics or args.verbose:
        return None
    codes: set[str] = set()
    for selector in select:
        codes.update(outcome.rules.matching_codes(selector))
    rule = outcome.rules.lookup(codes.pop()) if len(codes) == 1 else None
    if rule is None:
        return None
    doc = rule.explain()
    usage = rule_usage(rule)
    settings = RuleSettings(outcome.rules, loaded)
    status = settings.status(rule)
    severity = status.severity or next(
        (level.value for active, level in outcome.active if active.code == rule.code),
        rule.default_severity.value,
    )
    skipped = ""
    if outcome.report.skipped:
        match outcome.report.skipped.reason:
            case "disabled":
                skipped = f"Disabled explicitly {settings.status_origin(rule)}".rstrip()
            case "ignored":
                skipped = "Excluded by --ignore"
            case "missing_policy":
                skipped = f"Missing policy. Requires: {usage.requires}"
    return RuleBrief(
        code=rule.code,
        name=rule.name,
        status=f"{severity} · {status.state} {settings.status_origin(rule)}".rstrip(),
        instruction=doc.canonical,
        smell=doc.smell or doc.summary,
        no_smell=doc.no_smell,
        repair=doc.repair,
        group_by=doc.group_by,
        subject=doc.subject,
        enable=usage.enable if status.state == "off" and not usage.requires else "",
        skipped=skipped,
    )
