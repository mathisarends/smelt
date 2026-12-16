from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config import ConfigError
from smelt.engine.briefing import TargetError, build_briefing, resolve_target
from smelt.engine.briefing_text import render_briefing
from smelt.engine.check import CheckOptions, relative_scope, run_check
from smelt.engine.guide import build_guide, render_guide, resolve_guide_target
from smelt.engine.native_core import project_context
from smelt.engine.paths import missing_paths

if TYPE_CHECKING:
    import argparse
    from pathlib import Path


def context(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    try:
        ctx = project_context(loaded)
    except ConfigError as exc:
        raise loaded.explain_error(exc) from exc
    issues = missing_paths(ctx)
    if issues:
        raise loaded.explain_error(ConfigError(issues, loaded.path.name))
    raw = args.target
    if (
        raw is not None
        and raw not in ctx.model.features
        and ctx.files.path_for_module(raw) is None
    ):
        raw = relative_scope(loaded.root, cwd, raw)
    resolve = resolve_guide_target if args.guide else resolve_target
    try:
        target = resolve(ctx, raw)
    except TargetError as exc:
        raise CliError(str(exc), option="target", value=args.target) from exc
    if args.guide:
        guide = build_guide(ctx, target, loaded)
        if args.format == "json":
            console.print(json.dumps(guide.to_json(), indent=2))
        else:
            console.print(render_guide(guide), end="")
        return EXIT_OK
    try:
        outcome = run_check(loaded, CheckOptions(), context=ctx)
    except (AnalysisError, ConfigError) as exc:
        briefing = build_briefing(
            ctx, target, None, analysis_error=str(exc), loaded=loaded
        )
    else:
        briefing = build_briefing(ctx, target, outcome.report, loaded=loaded)
    if args.format == "json":
        console.print(json.dumps(briefing.to_json(), indent=2))
    else:
        console.print(render_briefing(briefing, ctx), end="")
    return EXIT_OK
