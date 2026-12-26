from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from enum import StrEnum
from functools import cached_property
from typing import TYPE_CHECKING

from smelt.config.source import SourceStore

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config.models import SmeltConfig
    from smelt.config.workspace import ArchitectureScope
    from smelt.model import ArchitectureModel

    from .contracts import ContractIndex
    from .coverage import CoverageIndex
    from .files import FileIndex
    from .python_version import PythonTargetResolver
    from .workspace_policy import WorkspaceIndex


class Index(StrEnum):
    FILES = "files"
    IMPORTS = "imports"
    MEMBERS = "member_usage"
    MODEL = "model"
    ORDERING = "ordering"
    SYNTAX = "syntax"
    TESTS = "test_syntax"
    WORKSPACE = "workspace"


@dataclass(frozen=True, slots=True)
class StartupLoad:
    entry: str
    extra: str
    imports: tuple[str, ...]
    modules: frozenset[str]

    def reaches(self, module: str | None) -> bool:
        return module is not None and module != self.entry and module in self.modules


class AnalysisContext:
    def __init__(
        self,
        root: Path,
        config: SmeltConfig,
        *,
        store: SourceStore | None = None,
    ) -> None:
        self.store = store if store is not None else SourceStore()
        self.root = self.store.resolve(root)
        self.config = config

    def architecture_view(self, scope: ArchitectureScope) -> AnalysisContext:
        model = self.model.parts[self.architecture_scopes.index(scope)]
        view = copy(self)
        view.config = scope.config
        view.model = model
        return view

    @cached_property
    def files(self) -> FileIndex:
        from .files import (  # smelt: ignore[architecture/forbidden-local-import] -- Load indexes only for checks that use them.
            FileIndex,
        )

        return FileIndex.discover(self.root, self.config, store=self.store)

    @cached_property
    def architecture_scopes(self) -> tuple[ArchitectureScope, ...]:
        from smelt.config.workspace import (  # smelt: ignore[architecture/forbidden-local-import] -- Defer workspace resolution to the architecture view.
            architecture_scopes,
        )

        return architecture_scopes(self.config)

    @cached_property
    def model(self) -> ArchitectureModel:
        from smelt.model import (  # smelt: ignore[architecture/forbidden-local-import] -- Keep model imports off the discovery path.
            ArchitectureModel,
        )

        if not self.architecture_scopes:
            return ArchitectureModel.build(
                self.config, self.files.sources, self.files.packages
            )
        return ArchitectureModel.combine(
            self.config,
            tuple(
                ArchitectureModel.build(
                    scope.config,
                    self.files.sources,
                    self.files.packages,
                    scope=scope.packages,
                )
                for scope in self.architecture_scopes
            ),
        )

    @cached_property
    def coverage(self) -> CoverageIndex:
        from .errors import (  # smelt: ignore[architecture/forbidden-local-import] -- Only a missing coverage index needs this error.
            AnalysisError,
        )

        msg = "policy coverage comes from a native core run of the project"
        raise AnalysisError(msg)

    @cached_property
    def startup_loads(self) -> tuple[StartupLoad, ...]:
        return ()

    @cached_property
    def workspace(self) -> WorkspaceIndex:
        from .workspace_policy import (  # smelt: ignore[architecture/forbidden-local-import] -- Defer workspace analysis until the first lookup.
            WorkspaceIndex,
        )

        return WorkspaceIndex(self.files)

    @cached_property
    def contracts(self) -> ContractIndex:
        from .contracts import (  # smelt: ignore[architecture/forbidden-local-import] -- Defer contract imports until the first lookup.
            ContractIndex,
        )

        return ContractIndex(self.files)

    @cached_property
    def resolve_python_target(self) -> PythonTargetResolver:
        from .python_version import (  # smelt: ignore[architecture/forbidden-local-import] -- Only version checks need the packaging parser.
            PythonTargetResolver,
        )

        return PythonTargetResolver(self.files, self.store)
