from __future__ import annotations

import tomllib
from functools import cached_property
from typing import TYPE_CHECKING, Any

from smelt.config.workspace import member_directories

from .errors import AnalysisError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from smelt.config.documents import TomlTable

    from .files import FileIndex


class WorkspaceIndex:
    def __init__(self, files: FileIndex) -> None:
        self._files = files
        self._store = files.store
        self._enabled = files.config.project.workspace == "uv"
        self._paths = (
            tuple(
                member.path
                for member in member_directories(files.root, store=files.store)
                if member.skipped is None
            )
            if self._enabled
            else ()
        )

    @property
    def members(self) -> tuple[str, ...]:
        return (".", *self._paths) if self._enabled else ()

    def member_for_path(self, path: str | None) -> str | None:
        if not self._enabled or path is None:
            return None
        owners = [m for m in self._paths if path == m or path.startswith(m + "/")]
        return max(owners, key=len) if owners else "."

    @cached_property
    def metadata(self) -> dict[str, TomlTable]:
        if not self._enabled:
            return {}
        return {path: self._read_project(path) for path in (".", *self._paths)}

    @cached_property
    def dependencies(self) -> dict[str, frozenset[str]]:
        names = self._project_names()
        root_sources = _sources(self.metadata.get(".", {}))
        declared: dict[str, frozenset[str]] = {}
        for path, data in self.metadata.items():
            project = data.get("project")
            if not isinstance(project, dict):
                continue
            dependencies = _requirements(project, path)
            if dependencies is None:
                continue
            local_sources = _sources(data)
            sources = {**root_sources, **local_sources}
            targets: set[str] = set()
            for name in _dependency_names(dependencies, path):
                member = names.get(name)
                if member is None:
                    continue
                base = path if name in local_sources else "."
                if name not in sources or self._is_source(
                    member, sources[name], base=base
                ):
                    targets.add(member)
            declared[path] = frozenset(targets)
        return declared

    def _is_source(self, member: str, source: object, *, base: str) -> bool:
        root = self._files.root
        for entry in _source_entries(source):
            if entry.get("workspace") is True:
                return True
            target = entry.get("path")
            if isinstance(target, str) and self._store.resolve(
                root / base / target
            ) == self._store.resolve(root / member):
                return True
        return False

    def _project_names(self) -> dict[str, str]:
        names: dict[str, str] = {}
        for path, data in self.metadata.items():
            project = data.get("project", {})
            name = project.get("name") if isinstance(project, dict) else None
            if isinstance(name, str):
                normalized = _canonical_name(name)
                if normalized in names:
                    raise AnalysisError(
                        f'duplicate workspace project name "{name}" in {names[normalized]} and {path}'
                    )
                names[normalized] = path
        return names

    def _read_project(self, member: str) -> TomlTable:
        path = self._files.root / member / "pyproject.toml"
        try:
            return tomllib.loads(self._store.read_text(path))
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
            raise AnalysisError(
                f"{member}/pyproject.toml: cannot read workspace metadata: {exc}"
            ) from exc


def _dependency_names(dependencies: list[str], path: str) -> Iterator[str]:
    from packaging.requirements import (  # smelt: ignore[architecture/forbidden-local-import] -- Member lookups do not parse requirements.
        InvalidRequirement,
        Requirement,
    )

    for dependency in dependencies:
        try:
            name = Requirement(dependency).name
        except InvalidRequirement as exc:
            raise AnalysisError(
                f"{path}/pyproject.toml: invalid dependency {dependency!r}: {exc}"
            ) from exc
        yield _canonical_name(name)


def _canonical_name(name: str) -> str:
    from packaging.utils import (  # smelt: ignore[architecture/forbidden-local-import] -- Member lookups do not compare project names.
        canonicalize_name,
    )

    return canonicalize_name(name)


def _sources(data: TomlTable) -> TomlTable:
    for key in ("tool", "uv", "sources"):
        value = data.get(key, {})
        if not isinstance(value, dict):
            return {}
        data = value
    return {_canonical_name(name): value for name, value in data.items()}


def _requirements(project: dict[str, Any], path: str) -> list[str] | None:
    dynamic = project.get("dynamic", [])
    if not isinstance(dynamic, list):
        raise AnalysisError(f"{path}/pyproject.toml: project.dynamic must be a list")
    if any(field in dynamic for field in ("dependencies", "optional-dependencies")):
        return None
    optional = project.get("optional-dependencies", {})
    if not isinstance(optional, dict):
        raise AnalysisError(
            f"{path}/pyproject.toml: project.optional-dependencies must be a table"
        )
    groups = {
        "dependencies": project.get("dependencies", []),
        **{
            f"optional-dependencies.{extra}": values
            for extra, values in optional.items()
        },
    }
    requirements: list[str] = []
    for field, values in groups.items():
        if not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise AnalysisError(
                f"{path}/pyproject.toml: project.{field} must be a list of requirements"
            )
        requirements.extend(values)
    return requirements


def _source_entries(value: object) -> list[TomlTable]:
    match value:
        case dict():
            return [value]
        case list():
            return [entry for entry in value if isinstance(entry, dict)]
        case _:
            return []
