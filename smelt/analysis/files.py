from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from smelt.analysis import native
from smelt.analysis.errors import AnalysisError
from smelt.config.source import SourceStore

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from smelt.config.models import SmeltConfig


@dataclass(frozen=True, slots=True)
class SourceFile:
    module: str
    path: str  # POSIX, relative to the project root
    absolute: Path
    is_package: bool  # an ``__init__.py``


@dataclass(frozen=True, slots=True)
class TestFile:
    path: str
    absolute: Path
    test_root: str

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass(slots=True)
class PackageDir:
    module: str
    path: str
    source_root: str


class _SourceReader:
    """Reads project files through the store, each path and text only once."""

    def __init__(self, root: Path, store: SourceStore) -> None:
        self._root = root
        self._store = store
        self._texts: dict[str, str] = {}
        self._lines: dict[str, list[str]] = {}
        # The SHA-256 of texts another reader checked, by path.
        self._observed: dict[str, str] = {}
        self._relative_paths: dict[Path, str] = {}
        self._resolved_paths: dict[Path, Path] = {}

    def line(self, path: str, number: int) -> str:
        if path not in self._lines:
            self._lines[path] = self.read_text(path).splitlines()
        lines = self._lines[path]
        return lines[number - 1] if 0 < number <= len(lines) else ""

    def relative(self, path: Path) -> str:
        cached = self._relative_paths.get(path)
        if cached is not None:
            return cached
        absolute = self.resolve(path)
        try:
            relative = absolute.relative_to(self._root).as_posix()
        except ValueError:
            try:
                relative_path = Path(os.path.relpath(absolute, self._root))
                relative = relative_path.as_posix()
            except ValueError:  # different Windows drives
                relative = absolute.as_posix()
        self._relative_paths[path] = relative
        return relative

    def resolve(self, path: Path) -> Path:
        resolved = self._resolved_paths.get(path)
        if resolved is None:
            resolved = self._store.resolve(path)
            self._resolved_paths[path] = resolved
        return resolved

    def read_text(self, path: str) -> str:
        cached = self._texts.get(path)
        if cached is None:
            # Python accepts a UTF-8 BOM, commonly written by Windows editors.
            try:
                cached = self._store.read_text(self._root / path, encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                raise AnalysisError(f"cannot read source {path}: {exc}") from exc
            expected = self._observed.get(path)
            if expected and hashlib.sha256(cached.encode()).hexdigest() != expected:
                msg = "source changed since the check; run the check again"
                raise AnalysisError(msg)
            self._texts[path] = cached
        return cached

    def observe(self, digests: Mapping[str, str]) -> None:
        self._observed.update(digests)


def _no_files() -> Mapping[str, Any]:
    return MappingProxyType({})


@dataclass(frozen=True)
class FileIndex:
    root: Path
    config: SmeltConfig
    sources: Mapping[str, SourceFile] = field(default_factory=_no_files)
    packages: Mapping[str, PackageDir] = field(default_factory=_no_files)
    tests: Mapping[str, TestFile] = field(default_factory=_no_files)
    # The other Python files below the test roots, such as shared fakes.
    test_support: Mapping[str, TestFile] = field(default_factory=_no_files)
    missing_root_packages: tuple[str, ...] = ()
    # YAML files by name alone, listed when a file naming policy reads them.
    yaml_paths: tuple[str, ...] = ()
    # AGENTS.md and CLAUDE.md files, listed when an instruction budget reads them.
    instruction_paths: tuple[str, ...] = ()
    store: SourceStore = field(default_factory=SourceStore, repr=False)
    _reader: _SourceReader = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", self.store.resolve(self.root))
        object.__setattr__(self, "_reader", _SourceReader(self.root, self.store))

    @classmethod
    def discover(
        cls, root: Path, config: SmeltConfig, *, store: SourceStore | None = None
    ) -> FileIndex:
        """The files the native core finds in the project below `root`."""
        store = store or SourceStore()
        project = config.project
        naming = config.structure.file_naming
        inventory = native.request(
            "--internal-files",
            {
                "root": str(store.resolve(root)),
                "root_packages": project.root_packages,
                "source_roots": project.source_roots,
                "test_roots": project.test_roots,
                "exclude": list(project.exclude_patterns),
                "yaml": naming.yaml_extension is not None
                or naming.compose_basename is not None,
                "instructions": config.max_instruction_words is not None,
            },
        )
        if "error" in inventory:
            raise AnalysisError(inventory["error"])
        return cls.from_inventory(root, config, inventory, store=store)

    @classmethod
    def from_inventory(
        cls,
        root: Path,
        config: SmeltConfig,
        inventory: Mapping[str, Any],
        *,
        store: SourceStore | None = None,
    ) -> FileIndex:
        """Index the sources, packages and tests the native core reported."""
        store = store or SourceStore()
        base = store.resolve(root)
        packages: dict[str, PackageDir] = {}
        for entry in inventory["packages"]:
            portion = PackageDir(entry["module"], entry["path"], entry["source_root"])
            packages.setdefault(portion.module, portion)
        sources = {
            entry["module"]: SourceFile(
                entry["module"],
                entry["path"],
                base / entry["path"],
                is_package=entry["is_package"],
            )
            for entry in inventory["sources"]
        }
        tests, test_support = (
            {
                entry["path"]: TestFile(
                    entry["path"], base / entry["path"], entry["test_root"]
                )
                for entry in inventory[key]
            }
            for key in ("tests", "test_support")
        )
        return cls(
            root=base,
            config=config,
            sources=MappingProxyType(sources),
            packages=MappingProxyType(packages),
            tests=MappingProxyType(tests),
            test_support=MappingProxyType(test_support),
            missing_root_packages=tuple(inventory["missing_root_packages"]),
            yaml_paths=tuple(inventory["yaml_paths"]),
            instruction_paths=tuple(inventory.get("instruction_paths", ())),
            store=store,
        )

    def relative(self, path: Path) -> str:
        return self._reader.relative(path)

    def resolve_path(self, path: Path) -> Path:
        return self._reader.resolve(path)

    @cached_property
    def by_path(self) -> dict[str, SourceFile]:
        return {source.path: source for source in self.sources.values()}

    def source_for_path(self, path: str) -> SourceFile | None:
        return self.by_path.get(path)

    def is_test_path(self, path: str) -> bool:
        """Recognize tests even when a test root overlaps a source package."""
        return path in self.tests or any(
            Path(path).is_relative_to(root) for root in self.config.project.test_roots
        )

    def path_for_module(self, module: str) -> str | None:
        source = self.sources.get(module)
        if source is not None:
            return source.path
        package = self.packages.get(module)
        return package.path if package else None

    def read_text(self, path: str) -> str:
        return self._reader.read_text(path)

    def observe(self, digests: Mapping[str, str]) -> None:
        """Record the texts another reader checked, so a later read rejects edits since."""
        self._reader.observe(digests)

    def line(self, path: str, number: int) -> str:
        return self._reader.line(path, number)

    def all_python_paths(self) -> Iterator[str]:
        yield from (source.path for source in self.sources.values())
        yield from self.tests

    def all_check_paths(self) -> Iterator[str]:
        yield from self.all_python_paths()
        yield from self.yaml_paths
        yield from self.instruction_paths
