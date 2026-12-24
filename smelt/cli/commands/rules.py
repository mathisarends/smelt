from __future__ import annotations

import json
from typing import TYPE_CHECKING, NamedTuple

from smelt.cli.project_settings import project_settings
from smelt.cli.rule_listing import print_families, print_listing, print_queue
from smelt.cli.support import EXIT_OK, CliError, Console
from smelt.engine.adoption import finding_counts, unused_integrations
from smelt.engine.rules.selection import rule_meta
from smelt.engine.rules.settings import catalog_status
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping
    from pathlib import Path

    from smelt.config.documents import JsonObject
    from smelt.diagnostics.report import RuleMeta
    from smelt.engine.rules.settings import RuleSettings, RuleStatus
    from smelt.rules.base import RuleContract, RuleSet


def rules(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    if args.counts and not args.unconfigured:
        raise CliError("--counts requires --unconfigured", option="--counts")
    settings = project_settings(args, cwd, required=args.unconfigured)
    rule_set = settings.rules if settings else build_rule_set()
    selected, unused = _selected_rules(args, settings, rule_set)
    status_of = settings.status if settings else catalog_status
    statuses = {rule.code: status_of(rule) for rule in selected}
    lists_rules = args.all or args.unconfigured or args.integrations
    if args.format == "text" and not lists_rules:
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
        entries = [
            _listing_entry(meta, statuses[meta.code], counts, unused=unused)
            for meta in metas
        ]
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


class _Selection(NamedTuple):
    rules: list[RuleContract]
    unused: set[str]


def _selected_rules(
    args: argparse.Namespace, settings: RuleSettings | None, rule_set: RuleSet
) -> _Selection:
    catalog = rule_set.rules
    if args.integrations:
        selected = [rule for rule in catalog if rule.integration is not None]
        return _Selection(selected, set())
    if args.unconfigured and settings is not None:
        undecided = settings.unconfigured_codes()
        selected = [rule for rule in catalog if rule.code in undecided]
        unused = unused_integrations(settings.loaded, selected)
        if args.format != "json" or not args.counts:
            selected = [rule for rule in selected if rule.code not in unused]
        return _Selection(selected, unused)
    if args.all or args.format != "text":
        return _Selection(list(catalog), set())
    configured = (
        {rule.code for rule in catalog} - settings.unconfigured_codes()
        if settings
        else set()
    )
    selected = [
        rule for rule in catalog if rule.integration is None or rule.code in configured
    ]
    return _Selection(selected, set())


def _listing_entry(
    meta: RuleMeta,
    status: RuleStatus,
    counts: Mapping[str, int] | None,
    *,
    unused: set[str],
) -> JsonObject:
    entry: JsonObject = {**meta.to_json(), **status.to_json()}
    if counts is not None:
        entry["findings"] = counts.get(meta.code)
        if meta.integration is not None:
            entry["framework_imported"] = meta.code not in unused
    return entry
