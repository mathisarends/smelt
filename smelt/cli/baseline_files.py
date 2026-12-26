from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, NamedTuple

from smelt.config import CONFIG_FILENAME
from smelt.config.workspace import DebtScope, debt_scopes, member_config_files

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig

_DEFAULT_DEBT = ".smelt/debt.json"


class DebtSetting(NamedTuple):
    path: str
    config: Path


def debt_targets(
    loaded: LoadedConfig, *, readonly: bool, show: bool = False
) -> tuple[DebtScope, ...]:
    if loaded.config.project.workspace != "uv":
        return (DebtScope(loaded.config.debt or _DEFAULT_DEBT),)
    if readonly:
        configured = debt_scopes(loaded.config)
        if loaded.member is not None:
            member_files = tuple(
                scope for scope in configured if scope.member == loaded.member
            )
            if member_files or not show:
                return member_files
            return tuple(scope for scope in configured if scope.member is None) or (
                DebtScope(posixpath.join(loaded.member, _DEFAULT_DEBT), loaded.member),
            )
        return configured
    from smelt.analysis.workspace import (  # smelt: ignore[architecture/forbidden-local-import] -- Only member debt needs the workspace inventory.
        workspace_members,
    )

    targets = []
    for member in workspace_members(loaded.root):
        if member.skipped is not None or (
            loaded.member is not None and member.path != loaded.member
        ):
            continue
        policy = loaded.config.members.get(member.path)
        relative = (
            policy.debt
            if policy is not None and policy.debt is not None
            else _DEFAULT_DEBT
        )
        targets.append(DebtScope(posixpath.join(member.path, relative), member.path))
    if loaded.member is None:
        targets.append(DebtScope(loaded.config.debt or _DEFAULT_DEBT))
    return tuple(sorted(targets, key=lambda scope: -len(scope.member or "")))


def enable_debt(loaded: LoadedConfig, scope: DebtScope) -> DebtSetting:
    if scope.member is None:
        setting = DebtSetting(scope.path, loaded.path)
    else:
        default = loaded.root / scope.member / CONFIG_FILENAME
        setting = DebtSetting(
            posixpath.relpath(scope.path, scope.member),
            member_config_files(loaded.root).get(scope.member, default),
        )
    _write_setting(setting.config, setting.path)
    return setting


def _write_setting(config: Path, relative: str) -> None:
    text = config.read_text(encoding="utf-8") if config.exists() else ""
    line = f"debt: {relative}"
    lines = text.splitlines()
    for index, existing in enumerate(lines):
        if existing.strip() in (f"# {line}", f"#{line}"):
            lines[index] = line
            config.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            return
    separator = "" if not text or text.endswith("\n") else "\n"
    config.write_text(f"{text}{separator}{line}\n", encoding="utf-8", newline="\n")
