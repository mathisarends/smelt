from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from smelt.config import ConfigError
from smelt.engine.paths import missing_paths, relative_scope
from smelt.engine.project_context import project_context
from smelt.engine.rules.settings import RuleSettings
from smelt.engine.targets import TargetError, resolve_target
from smelt.rules.registry import build_rule_set

from .support import CliError

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.analysis.context import AnalysisContext
    from smelt.config import LoadedConfig
    from smelt.engine.targets import Target


class ResolvedTargets(NamedTuple):
    context: AnalysisContext
    targets: list[Target]


def raise_explained_refusal(loaded: LoadedConfig, cwd: Path, raws: list[str]) -> None:
    resolve_targets(loaded, cwd, raws)
    RuleSettings(build_rule_set(loaded, lazy=True), loaded)


def resolve_targets(
    loaded: LoadedConfig, cwd: Path, raws: list[str]
) -> ResolvedTargets:
    try:
        document_targets = tuple(
            relative_scope(loaded.root, cwd, raw) for raw in raws if raw.endswith(".md")
        )
        ctx = project_context(loaded, document_targets=document_targets)
    except ConfigError as exc:
        raise loaded.explain_error(exc) from exc
    issues = missing_paths(ctx, loaded)
    if issues:
        raise loaded.explain_error(ConfigError(issues, loaded.path.name))
    targets = [_resolve(ctx, cwd, raw) for raw in raws or [""]]
    return ResolvedTargets(ctx, targets)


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
