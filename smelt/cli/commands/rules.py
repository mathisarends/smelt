from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.cli.project_settings import project_settings
from smelt.cli.rule_listing import print_families, print_listing, print_queue
from smelt.cli.support import EXIT_OK, CliError, Console
from smelt.engine.adoption import finding_counts, unused_integrations
from smelt.engine.rules.selection import rule_meta
from smelt.engine.rules.settings import catalog_status
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    import argparse
    from pathlib import Path


def rules(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    if args.counts and not args.unconfigured:
        raise CliError("--counts requires --unconfigured", option="--counts")
    settings = project_settings(args, cwd, required=args.unconfigured)
    rule_set = settings.rules if settings else build_rule_set()
    selected = list(rule_set.rules)
    unused: set[str] = set()
    if args.integrations:
        selected = [rule for rule in selected if rule.integration is not None]
    elif args.unconfigured and settings is not None:
        undecided = settings.unconfigured_codes()
        selected = [rule for rule in selected if rule.code in undecided]
        unused = unused_integrations(settings.loaded, selected)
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
    status_of = settings.status if settings else catalog_status
    statuses = {rule.code: status_of(rule) for rule in selected}
    if args.format == "text" and not (
        args.all or args.unconfigured or args.integrations
    ):
        families = {rule.category for rule in selected}
        print_families(console, statuses, settings, families=families)
        return EXIT_OK
    metas = [rule_meta(rule) for rule in selected]
    counts = (
        finding_counts(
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
            entry.update(statuses[meta.code].to_json())
            if counts is not None:
                entry["findings"] = counts.get(meta.code)
                if meta.integration is not None:
                    entry["framework_imported"] = meta.code not in unused
            entries.append(entry)
        console.print(json.dumps(entries, indent=2))
        return EXIT_OK
    if counts is not None and settings is not None:
        print_queue(console, metas, counts)
        return EXIT_OK
    print_listing(
        console,
        metas,
        statuses,
        integrations=args.integrations,
        source=settings.source if settings else None,
    )
    return EXIT_OK
