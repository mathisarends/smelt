from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.config.errors import ConfigError
from smelt.engine.briefing import build_briefing
from smelt.engine.briefing_text import render_briefing
from smelt.engine.check import CheckOptions, run_check
from smelt.engine.guide import write_guide
from smelt.engine.native_core import project_context
from smelt.engine.paths import missing_paths, relative_scope
from smelt.engine.rules.settings import RuleSettings
from smelt.engine.targets import TargetError, resolve_target
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from smelt.analysis.context import AnalysisContext
    from smelt.config.loader import LoadedConfig
    from smelt.engine.targets import Target


def context(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    if args.guide or (args.format == "text" and not args.verbose):
        return _guide(args, console, loaded, cwd=cwd)
    ctx, targets = _targets(loaded, cwd, args.targets)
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
        _raise_explained_refusal(loaded, cwd, args.targets)
        raise
    console.print(text, end="")
    return EXIT_OK


def _raise_explained_refusal(loaded: LoadedConfig, cwd: Path, raws: list[str]) -> None:
    _targets(loaded, cwd, raws)
    RuleSettings(build_rule_set(loaded, lazy=True), loaded)


def _targets(
    loaded: LoadedConfig, cwd: Path, raws: list[str]
) -> tuple[AnalysisContext, list[Target]]:
    try:
        document_targets = tuple(
            relative_scope(loaded.root, cwd, raw) for raw in raws if raw.endswith(".md")
        )
        ctx = project_context(loaded, document_targets=document_targets)
    except ConfigError as exc:
        raise loaded.explain_error(exc) from exc
    issues = missing_paths(ctx)
    if issues:
        raise loaded.explain_error(ConfigError(issues, loaded.path.name))
    return ctx, [_resolve(ctx, cwd, raw) for raw in raws or [""]]


def _resolve(ctx: AnalysisContext, cwd: Path, raw: str | None) -> Target:
    original = raw
    if (
        raw is not None
        and raw not in ctx.model.features
        and ctx.files.path_for_module(raw) is None
    ):
        raw = relative_scope(ctx.root, cwd, raw)
    try:
        return resolve_target(ctx, raw)
    except TargetError as exc:
        raise CliError(str(exc), option="target", value=original) from exc
