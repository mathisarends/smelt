from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from smelt.rules.testing.location import mirror_path

from .targets import TargetKind

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.analysis.context import AnalysisContext
    from smelt.analysis.contracts import ContractBrief, OptionBrief, PolicyBrief
    from smelt.analysis.python_version import PythonTarget
    from smelt.config.models import (
        ImportStyleConfig,
        OrderingConfig,
        TestsConfig,
        TypeDispatchConfig,
    )

    from .targets import Target


@dataclass(frozen=True, slots=True, kw_only=True)
class ModulePolicies:
    contracts: tuple[ContractBrief, ...]
    canonical_exports: Mapping[str, str]
    file_naming: Mapping[str, str]
    import_style: PolicyBrief[ImportStyleConfig] | None
    headers: Mapping[str, OptionBrief]
    naming: Mapping[str, OptionBrief]
    ordering: PolicyBrief[OrderingConfig] | None
    type_dispatch: PolicyBrief[TypeDispatchConfig] | None
    python_target: PythonTarget
    tests: TestsConfig
    max_patches_per_test: int | None
    test_locations: tuple[str, ...]


def module_policies(
    ctx: AnalysisContext, target: Target, *, module: str | None, path: str | None
) -> ModulePolicies:
    structure = ctx.config.structure
    file_naming = structure.file_naming.model_dump(exclude_none=True)
    return ModulePolicies(
        contracts=tuple(ctx.contracts.describe(module)),
        canonical_exports=MappingProxyType(dict(structure.canonical_exports)),
        file_naming=MappingProxyType(file_naming),
        import_style=ctx.contracts.import_style(module),
        headers=MappingProxyType(
            ctx.contracts.option_briefs(
                module, ("module_docstrings", "future_annotations")
            )
        ),
        naming=MappingProxyType(
            ctx.contracts.option_briefs(module, ("private_modules",))
        ),
        ordering=ctx.contracts.ordering(module),
        type_dispatch=ctx.contracts.type_dispatch(module),
        python_target=ctx.resolve_python_target(ctx.root / path if path else None),
        tests=ctx.config.tests,
        max_patches_per_test=ctx.config.max_patches_per_test,
        test_locations=_test_locations(ctx, target),
    )


def _test_locations(ctx: AnalysisContext, target: Target) -> tuple[str, ...]:
    tests = ctx.config.tests
    if tests.layout != "mirror":
        return ("no layout enforced",)
    source = ctx.files.sources.get(target.module or "")
    is_module = source is not None and not source.is_package
    if target.module and (target.planned or is_module):
        path = mirror_path(ctx, target.module)
        return (f"mirror at {path}",) if path else ("mirror the source tree",)
    if target.feature is not None:
        package = ctx.model.feature_package_for(target.feature)
        path = mirror_path(ctx, f"{package}.<layer>.<module>")
        if path:
            return (f"mirror at {path}",)
    if target.kind is TargetKind.PACKAGE and target.module:
        path = mirror_path(ctx, f"{target.module}.<module>")
        if path:
            return (f"mirror at {path}",)
    return (f"mirror the source tree ({tests.mirror})",)
