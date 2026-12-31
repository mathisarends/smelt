from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self, TypedDict

from smelt.config.source import SourceStore

from . import native
from .errors import AnalysisError

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from smelt.config.models import SmeltConfig


@dataclass(frozen=True, slots=True)
class SourceFile:
    module: str
    path: str
    absolute: Path
    is_package: bool


@dataclass(frozen=True, slots=True)
class TestFile:
    path: str
    absolute: Path
    test_root: str

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


@dataclass(frozen=True, slots=True)
class PackageDir:
    module: str
    path: str
    source_root: str


class _SourceReader:
    def __init__(self, root: Path, store: SourceStore) -> None:
        self._root = root
        self._store = store
        self._texts: dict[str, str] = {}
        self._lines: dict[str, list[str]] = {}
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
            except ValueError:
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


def _no_files[T]() -> Mapping[str, T]:
    return MappingProxyType({})


class DocumentBrief(TypedDict):
    excluded: bool
    planned: bool
    markdown: bool
    allowed: bool
    words: int | None
    pattern: str | None
    max_words: int | None
    remaining: int | None
    ignored: list[str]


@dataclass(frozen=True)
class FileIndex:
    root: Path
    config: SmeltConfig
    sources: Mapping[str, SourceFile] = field(default_factory=_no_files)
    packages: Mapping[str, PackageDir] = field(default_factory=_no_files)
    tests: Mapping[str, TestFile] = field(default_factory=_no_files)
    test_support: Mapping[str, TestFile] = field(default_factory=_no_files)
    missing_root_packages: tuple[str, ...] = ()
    yaml_paths: tuple[str, ...] = ()
    document_paths: tuple[str, ...] = ()
    forbidden_directories: tuple[str, ...] = ()
    document_briefs: Mapping[str, DocumentBrief] = field(default_factory=_no_files)
    import_roots: Mapping[str, frozenset[str]] = field(default_factory=_no_files)
    store: SourceStore = field(default_factory=SourceStore, repr=False)
    _reader: _SourceReader = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", self.store.resolve(self.root))
        object.__setattr__(self, "_reader", _SourceReader(self.root, self.store))

    @classmethod
    def discover(
        cls,
        root: Path,
        config: SmeltConfig,
        *,
        store: SourceStore | None = None,
        include_imports: bool = False,
    ) -> FileIndex:
        store = store or SourceStore()
        project = config.project
        naming = config.structure.file_naming
        inventory: dict[str, Any] = native.request(
            "--internal-files",
            {
                "root": str(store.resolve(root)),
                "root_packages": project.root_packages,
                "source_roots": project.source_roots,
                "test_roots": project.test_roots,
                "exclude": list(project.exclude_patterns),
                "yaml": naming.yaml_extension is not None
                or naming.compose_basename is not None,
                "import_roots": include_imports,
                "instructions": config.max_instruction_words is not None,
                "document_budgets": config.docs.prose_budgets,
                "workspace_members": list(config.workspace_packages),
                "forbidden_directories": project.forbidden_directories,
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
    ) -> Self:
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
        import_roots = {
            scope: frozenset(roots)
            for scope, roots in inventory.get("import_roots", {}).items()
        }
        return cls(
            root=base,
            config=config,
            sources=MappingProxyType(sources),
            packages=MappingProxyType(packages),
            tests=MappingProxyType(tests),
            test_support=MappingProxyType(test_support),
            missing_root_packages=tuple(inventory["missing_root_packages"]),
            yaml_paths=tuple(inventory["yaml_paths"]),
            document_paths=tuple(inventory.get("document_paths", ())),
            forbidden_directories=tuple(inventory["forbidden_directories"]),
            document_briefs=MappingProxyType(inventory.get("document_briefs", {})),
            import_roots=MappingProxyType(import_roots),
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

    def is_test_path(self, path: str | None) -> bool:
        if path is None or not path.endswith(".py"):
            return False
        return (
            path in self.tests
            or path in self.test_support
            or any(
                Path(path).is_relative_to(root)
                for root in self.config.project.test_roots
            )
        )

    def is_test_support(self, path: str) -> bool:
        if path in self.test_support:
            return True
        if path in self.tests or not self.is_test_path(path):
            return False
        name = path.rsplit("/", 1)[-1]
        return (
            name != "conftest.py"
            and not name.startswith("test_")
            and not name.endswith("_test.py")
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
        self._reader.observe(digests)

    def line(self, path: str, number: int) -> str:
        return self._reader.line(path, number)

    def all_python_paths(self) -> Iterator[str]:
        yield from (source.path for source in self.sources.values())
        yield from self.tests
        yield from self.test_support

    def all_check_paths(self) -> Iterator[str]:
        yield from self.all_python_paths()
        yield from self.yaml_paths
        yield from self.document_paths
        yield from self.forbidden_directories
