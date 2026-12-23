from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError
from smelt.cli.support import EXIT_OK, Console, load_project_config
from smelt.cli.targets import raise_explained_refusal, resolve_targets
from smelt.config.errors import ConfigError
from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.check import CheckOptions
from smelt.engine.check_run import run_check
from smelt.engine.guide import write_guide

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.config import LoadedConfig


def context(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    if args.guide or (args.format == "text" and not args.verbose):
        return _guide(args, console, loaded, cwd=cwd)
    ctx, targets = resolve_targets(loaded, cwd, args.targets)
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


def _guide(
    args: argparse.Namespace, console: Console, loaded: LoadedConfig, *, cwd: Path
) -> int:
    try:
        text = write_guide(
            loaded, cwd, args.targets, full=args.guide, as_json=args.format == "json"
        )
    except AnalysisError:
        raise_explained_refusal(loaded, cwd, args.targets)
        raise
    console.print(text, end="")
    return EXIT_OK
