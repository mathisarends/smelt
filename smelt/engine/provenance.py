from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from smelt.model import is_within

from .coverage import policy_hash

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.config import LoadedConfig
    from smelt.config.replaced_lists import DroppedEntries


@dataclass(frozen=True, slots=True)
class WorkspacePolicy:
    member: str
    architecture: str | None
    rules: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PolicySources:
    policy_hash: str
    diagnostics: tuple[str, ...]
    dropped_entries: tuple[DroppedEntries, ...]
    workspace: WorkspacePolicy | None


def policy_sources(
    ctx: AnalysisContext, loaded: LoadedConfig, *, path: str | None, module: str | None
) -> PolicySources:
    return PolicySources(
        policy_hash(ctx.config, extensions=loaded.extensions),
        tuple(str(issue) for issue in loaded.diagnostics),
        loaded.dropped_entries(),
        _workspace_policy(ctx, path, loaded=loaded, module=module),
    )


def _workspace_policy(
    ctx: AnalysisContext,
    path: str | None,
    *,
    loaded: LoadedConfig,
    module: str | None,
) -> WorkspacePolicy | None:
    if path is None and module is not None and module in ctx.files.packages:
        path = ctx.files.packages[module].path
    member = ctx.workspace.member_for_path(path)
    if member is None:
        return None
    root_config = loaded.path.name
    inputs = (
        list(loaded.inputs[: loaded.inputs.index(loaded.path) + 1])
        if loaded.path in loaded.inputs
        else [loaded.path]
    )
    member_file = loaded.origins.get(f"members.{member}")
    if member_file is not None:
        inputs.append(Path(member_file))
    config = loaded.config.members.get(member)
    architecture = None
    if member_file is not None and config is not None and config.governs_architecture:
        architecture = loaded.display_source(
            loaded.origins.get(f"members.{member}.architecture", member_file)
        )
    elif member == "." and loaded.config.architecture.has_layout:
        architecture = root_config
        if (origin := loaded.origins.get("architecture")) and origin.endswith(".smelt"):
            architecture = loaded.display_source(origin)
    sources = [loaded.display_source(path.as_posix()) for path in inputs]
    if module is not None:
        sources.extend(
            f"overrides ({contract.name})"
            for contract in sorted(
                ctx.contracts.resolved, key=lambda item: len(item.package)
            )
            if contract.spec.rules and is_within(module, contract.package)
        )
    return WorkspacePolicy(member, architecture, tuple(sources))
