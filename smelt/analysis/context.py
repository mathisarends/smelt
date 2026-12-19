from __future__ import annotations

from copy import copy
from enum import StrEnum
from functools import cached_property
from typing import TYPE_CHECKING, Any

from smelt.config.source import SourceStore

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from smelt.analysis.contracts import ContractIndex
    from smelt.analysis.coverage import CoverageIndex
    from smelt.analysis.files import FileIndex
    from smelt.analysis.python_version import PythonTargetIndex
    from smelt.analysis.workspace_policy import WorkspaceIndex
    from smelt.config.models import SmeltConfig
    from smelt.config.workspace import ArchitectureScope
    from smelt.model import ArchitectureModel


class Index(StrEnum):
    FILES = "files"
    IMPORTS = "imports"
    MEMBERS = "member_usage"
    MODEL = "model"
    ORDERING = "ordering"
    SYNTAX = "syntax"
    TESTS = "test_syntax"
    WORKSPACE = "workspace"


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
        from smelt.analysis.files import (  # noqa: PLC0415 -- Load indexes only for checks that use them.
            FileIndex,
        )

        return FileIndex.discover(self.root, self.config, store=self.store)

    @cached_property
    def architecture_scopes(self) -> tuple[ArchitectureScope, ...]:
        from smelt.config.workspace import (  # noqa: PLC0415 -- Defer workspace resolution to the architecture view.
            architecture_scopes,
        )

        return architecture_scopes(self.config)

    @cached_property
    def model(self) -> ArchitectureModel:
        from smelt.model import (  # noqa: PLC0415 -- Keep model imports off the discovery path.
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
        from smelt.analysis.errors import (  # noqa: PLC0415 -- Only a missing coverage index needs this error.
            AnalysisError,
        )

        msg = "policy coverage comes from a native core run of the project"
        raise AnalysisError(msg)

    @cached_property
    def startup_loads(self) -> tuple[Mapping[str, Any], ...]:
        return ()

    @cached_property
    def workspace(self) -> WorkspaceIndex:
        from smelt.analysis.workspace_policy import (  # noqa: PLC0415 -- Defer workspace analysis until the first lookup.
            WorkspaceIndex,
        )

        return WorkspaceIndex(self.files)

    @cached_property
    def contracts(self) -> ContractIndex:
        from smelt.analysis.contracts import (  # noqa: PLC0415 -- Defer contract imports until the first lookup.
            ContractIndex,
        )

        return ContractIndex(self.files)

    @cached_property
    def python_targets(self) -> PythonTargetIndex:
        from smelt.analysis.python_version import (  # noqa: PLC0415 -- Only version checks need the packaging parser.
            PythonTargetIndex,
        )

        return PythonTargetIndex(self.files, self.store)
