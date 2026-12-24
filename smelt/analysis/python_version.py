from __future__ import annotations

import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config.source import SourceStore

    from .files import FileIndex


class PythonVersion(NamedTuple):
    major: int
    minor: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}"


@dataclass(frozen=True, slots=True)
class PythonTarget:
    minimum: PythonVersion | None
    source: str | None
    requires_python: str | None = None
    uncertainty: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "minimum": str(self.minimum) if self.minimum else None,
            "source": self.source,
            "requires_python": self.requires_python,
            "uncertainty": self.uncertainty,
        }


@dataclass(frozen=True, slots=True)
class DependencyFloor:
    declaration: str
    minimum: Version | None

    def at_least(self, version: str) -> bool:
        return self.minimum is not None and self.minimum >= Version(version)


class PythonTargetResolver:
    def __init__(self, files: FileIndex, store: SourceStore) -> None:
        self.files = files
        self._store = store
        self._cache: dict[Path, PythonTarget] = {}

    def __call__(self, path: Path | None = None) -> PythonTarget:
        override = self.files.config.project.python_version
        if override is not None:
            major, minor = override.split(".")
            return PythonTarget(
                PythonVersion(int(major), int(minor)), "project.python_version"
            )
        return self.declared_for_path(path)

    def declared_for_path(self, path: Path | None) -> PythonTarget:
        directory = self.files.root
        if path is not None:
            directory = path.parent if path.suffix == ".py" else path
        directory = self.files.resolve_path(directory)
        boundary = self._boundary(directory)
        if boundary is None:
            return PythonTarget(
                None, None, uncertainty="path is outside the declared source roots"
            )
        if directory not in self._cache:
            self._search(directory, boundary)
        return self._cache[directory]

    def dependency_floor(self, source: str, name: str) -> DependencyFloor | None:
        if not source.endswith("pyproject.toml"):
            return None
        try:
            data = tomllib.loads(self._store.read_text(self.files.root / source))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError):
            return None
        project = data.get("project")
        dependencies = (
            project.get("dependencies") if isinstance(project, dict) else None
        )
        if not isinstance(dependencies, list):
            return None
        requested = canonicalize_name(name)
        for value in dependencies:
            if not isinstance(value, str):
                continue
            try:
                dependency = Requirement(value)
            except InvalidRequirement:
                continue
            if (
                dependency.marker is not None
                or canonicalize_name(dependency.name) != requested
            ):
                continue
            if not dependency.specifier:
                return None
            bounds = (
                Version(spec.version.removesuffix(".*"))
                for spec in dependency.specifier
                if spec.operator in {">=", ">", "~=", "=="}
            )
            return DependencyFloor(str(dependency), max(bounds, default=None))
        return None

    def _boundary(self, directory: Path) -> Path | None:
        root = self.files.root
        if directory.is_relative_to(root):
            return root
        declared = (
            self.files.resolve_path(root / entry)
            for entry in self.files.config.project.source_roots
        )
        source_roots = [entry for entry in declared if directory.is_relative_to(entry)]
        if not source_roots:
            return None
        return max(source_roots, key=lambda entry: len(entry.parts)).parent

    def _search(self, directory: Path, boundary: Path) -> None:
        visited: list[Path] = []
        target: PythonTarget | None = None
        for current in (directory, *directory.parents):
            if target is not None or not current.is_relative_to(boundary):
                break
            visited.append(current)
            metadata = current / "pyproject.toml"
            if current in self._cache:
                target = self._cache[current]
            elif self._store.is_file(metadata):
                target = self._read(metadata)
        result = target or PythonTarget(
            None, None, uncertainty="no declared minimum Python version"
        )
        self._cache |= dict.fromkeys(visited, result)

    def _read(self, path: Path) -> PythonTarget | None:
        source = self.files.relative(path)
        try:
            data = tomllib.loads(self._store.read_text(path))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
            return PythonTarget(
                None, source, uncertainty=f"cannot read Python metadata: {exc}"
            )
        project = data.get("project")
        if project is None:
            return None
        if not isinstance(project, dict):
            return PythonTarget(
                None, source, uncertainty="project metadata is not a table"
            )
        spec = project.get("requires-python")
        if not isinstance(spec, str):
            return PythonTarget(
                None, source, uncertainty="project has no string requires-python"
            )
        return _minimum_from_requires_python(spec, source)


def _minimum_from_requires_python(spec: str, source: str) -> PythonTarget:
    bounds: list[Version] = []
    try:
        for item in SpecifierSet(spec):
            if item.operator in {">=", ">", "~=", "=="}:
                version = Version(item.version.removesuffix(".*"))
                if version.is_prerelease or version.is_devrelease:
                    return PythonTarget(
                        None,
                        source,
                        spec,
                        "prerelease minimum is not a stable Python target",
                    )
                bounds.append(version)
            elif item.operator == "===":
                return PythonTarget(
                    None,
                    source,
                    spec,
                    "arbitrary version equality has no inferred Python minimum",
                )
    except (InvalidSpecifier, InvalidVersion) as exc:
        return PythonTarget(None, source, spec, f"invalid requires-python: {exc}")
    if not bounds:
        return PythonTarget(
            None, source, spec, "requires-python has no explicit lower bound"
        )
    release = max(bounds).release
    return PythonTarget(
        PythonVersion(release[0], release[1] if len(release) > 1 else 0), source, spec
    )
