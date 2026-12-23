from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

from smelt.config.discovery import build_package_settings, packages_in
from smelt.config.source import SourceStore
from smelt.config.workspace import WorkspaceError, member_directories

from .errors import AnalysisError

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config.workspace import MemberDirectory


@dataclass(frozen=True, slots=True)
class WorkspaceMember:
    path: str
    source_root: str | None = None
    packages: tuple[str, ...] = ()
    namespace: tuple[str, ...] = ()
    skipped: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "source_root": self.source_root,
            "packages": list(self.packages),
            "skipped": self.skipped,
        }


class ImportRoot(NamedTuple):
    base: Path
    packages: list[Path]
    namespaces: list[Path]


def import_root(
    directory: Path, *, store: SourceStore | None = None
) -> ImportRoot | None:
    store = store or SourceStore()
    declared, namespace = build_package_settings(directory, store=store)
    for base in (directory / "src", directory):
        allowed = base.name == "src" or namespace or bool(declared)
        found = packages_in(base, namespace=allowed, store=store)
        if declared:
            found = [p for p in found if p.name in declared] or found
        if found:
            namespaces = [p for p in found if not any(store.glob(p, "*.py"))]
            return ImportRoot(base, found, namespaces)
    return None


def workspace_members(
    root: Path, *, strict: bool = False, store: SourceStore | None = None
) -> list[WorkspaceMember]:
    store = store or SourceStore()
    try:
        directories = member_directories(root, strict=strict, store=store)
    except WorkspaceError as exc:
        raise AnalysisError(str(exc)) from exc
    return [_member(root, directory, store=store) for directory in directories]


def _member(
    root: Path, member: MemberDirectory, *, store: SourceStore
) -> WorkspaceMember:
    if member.skipped is not None:
        return WorkspaceMember(member.path, skipped=member.skipped)
    directory = root / member.path
    relative = directory.relative_to(root).as_posix()
    located = import_root(directory, store=store)
    if located is None:
        reason = "no Python package in src/ or the member directory"
        return WorkspaceMember(relative, skipped=reason)
    base, packages, namespaces = located
    return WorkspaceMember(
        relative,
        source_root=base.relative_to(root).as_posix(),
        packages=tuple(p.name for p in packages),
        namespace=tuple(p.name for p in namespaces),
    )
