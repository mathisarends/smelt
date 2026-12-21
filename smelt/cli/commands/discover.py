from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config.errors import ConfigError
from smelt.engine.briefing import TargetError, build_briefing
from smelt.engine.guide import build_guide, render_guides, resolve_guide_target
from smelt.engine.native_core import project_context
from smelt.engine.paths import missing_paths, relative_scope
from smelt.engine.rule_settings import RuleSettings
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.analysis.context import AnalysisContext
    from smelt.engine.briefing import Target


def context(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    try:
        document_targets = tuple(
            relative_scope(loaded.root, cwd, raw)
            for raw in args.targets or ()
            if raw.endswith(".md")
        )
        ctx = project_context(loaded, document_targets=document_targets)
    except ConfigError as exc:
        raise loaded.explain_error(exc) from exc
    issues = missing_paths(ctx)
    if issues:
        raise loaded.explain_error(ConfigError(issues, loaded.path.name))
    targets = [_resolve(ctx, cwd, raw) for raw in args.targets or [None]]
    if args.guide or (args.format == "text" and not args.verbose):
        settings = RuleSettings(build_rule_set(loaded, lazy=True), loaded)
        guides = [
            build_guide(ctx, target, loaded, settings=settings) for target in targets
        ]
        if args.format == "json":
            documents = [guide.to_json() for guide in guides]
            console.print(
                json.dumps(documents[0] if len(documents) == 1 else documents, indent=2)
            )
        else:
            for warning in loaded.warnings:
                console.print(f"Configuration warning: {warning}")
            console.print(render_guides(guides, full=args.guide), end="")
        return EXIT_OK
    from smelt.engine.briefing_text import (  # noqa: PLC0415 -- The default guide prints no architecture briefing.
        render_briefing,
    )
    from smelt.engine.check import (  # noqa: PLC0415 -- The default guide checks nothing.
        CheckOptions,
        run_check,
    )

    error = None
    report = None
    try:
        report = run_check(loaded, CheckOptions(), context=ctx).report
    except (AnalysisError, ConfigError) as exc:
        error = str(exc)
    briefings = [
        build_briefing(ctx, target, report, analysis_error=error, loaded=loaded)
        for target in targets
    ]
    if args.format == "json":
        documents = [briefing.to_json() for briefing in briefings]
        console.print(
            json.dumps(documents[0] if len(documents) == 1 else documents, indent=2)
        )
    else:
        for briefing in briefings:
            console.print(render_briefing(briefing, ctx), end="")
    return EXIT_OK


def _resolve(ctx: AnalysisContext, cwd: Path, raw: str | None) -> Target:
    original = raw
    if (
        raw is not None
        and raw not in ctx.model.features
        and ctx.files.path_for_module(raw) is None
    ):
        raw = relative_scope(ctx.root, cwd, raw)
    try:
        return resolve_guide_target(ctx, raw)
    except TargetError as exc:
        raise CliError(str(exc), option="target", value=original) from exc
