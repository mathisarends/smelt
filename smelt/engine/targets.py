from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from smelt.config.errors import did_you_mean

from .document_context import DocumentContext

if TYPE_CHECKING:
    from smelt.analysis.context import AnalysisContext
    from smelt.analysis.files import PackageDir
    from smelt.model import ArchitectureModel, ModuleInfo


class TargetError(ValueError):
    pass


class TargetKind(StrEnum):
    PROJECT = "project"
    FEATURE = "feature"
    PACKAGE = "package"
    MODULE = "module"
    TEST = "test"
    DOCUMENT = "document"


@dataclass(frozen=True, slots=True)
class Target:
    kind: TargetKind
    feature: str | None = None
    module: str | None = None
    path: str | None = None
    planned: bool = False
    document: DocumentContext | None = None


def resolve_target(ctx: AnalysisContext, raw: str | None) -> Target:
    if raw is None or raw.strip("/") in ("", "."):
        return Target(TargetKind.PROJECT)
    path = raw.strip("/")
    outside_modules = _document_or_test(ctx, path)
    if outside_modules is not None:
        return outside_modules
    model = ctx.model
    if raw in model.features:
        return Target(TargetKind.FEATURE, feature=raw)
    target = _existing_module(ctx, raw, path) or _planned_module(ctx, path)
    if target is not None:
        return target
    candidates = [*model.features, *(p.path for p in ctx.files.packages.values())]
    msg = (
        f'"{raw}" is neither a feature nor a source path{did_you_mean(raw, candidates)}'
    )
    if model.features:
        msg += f"; features: {', '.join(sorted(model.features))}"
    raise TargetError(msg)


def governing_view(ctx: AnalysisContext, target: Target) -> tuple[AnalysisContext, str]:
    model = ctx.model
    if not model.parts:
        return ctx, "architecture"
    module = target.module
    if module is None and target.feature is not None:
        module = model.feature_package_for(target.feature)
    if module is None:
        return ctx, "architecture"
    part = model.part_for(module)
    if part is model:
        return ctx, "architecture"
    index = model.parts.index(part)
    scope = ctx.architecture_scopes[index]
    return ctx.architecture_view(scope), scope.location


def target_info(model: ArchitectureModel, target: Target) -> ModuleInfo | None:
    if target.module is None:
        return None
    if target.planned and target.path is not None:
        return model.planned_info(
            target.module, is_package=PurePosixPath(target.path).name == "__init__.py"
        )
    return model.info(target.module)


def target_package(model: ArchitectureModel, target: Target) -> str | None:
    if target.feature is None:
        return None
    return model.feature_package_for(target.feature)


def _document_or_test(ctx: AnalysisContext, path: str) -> Target | None:
    if path.endswith(".md"):
        document = DocumentContext.for_path(ctx, path)
        if document is not None:
            return Target(
                TargetKind.DOCUMENT,
                path=path,
                planned=document.planned,
                document=document,
            )
    if ctx.files.is_test_path(path):
        planned = not ctx.store.exists(ctx.root / path)
        return Target(TargetKind.TEST, path=path, planned=planned)
    return None


def _existing_module(ctx: AnalysisContext, raw: str, path: str) -> Target | None:
    module_path = ctx.files.path_for_module(raw)
    if module_path is not None:
        path = module_path
    source = ctx.files.source_for_path(path)
    if source is not None:
        return _module_target(ctx.model, TargetKind.MODULE, source.module, path=path)
    package = _package_at(ctx, path)
    if package is not None:
        return _module_target(ctx.model, TargetKind.PACKAGE, package.module, path=path)
    inventory = next(
        (
            entry
            for entry in ctx.coverage.entries
            if entry.path == path or entry.module == raw
        ),
        None,
    )
    if inventory is None:
        return None
    return Target(TargetKind.MODULE, module=inventory.module, path=inventory.path)


def _module_target(
    model: ArchitectureModel, kind: TargetKind, module: str, *, path: str
) -> Target:
    info = model.info(module)
    return Target(kind, info.feature if info else None, module, path)


def _planned_module(ctx: AnalysisContext, path: str) -> Target | None:
    planned = PurePosixPath(path)
    if ctx.store.exists(ctx.root / path) or planned.suffix != ".py":
        return None
    for parent in planned.parents:
        ancestor = _package_at(ctx, str(parent))
        if ancestor is None:
            continue
        segments = planned.relative_to(parent).with_suffix("").parts
        if all(segment.isidentifier() for segment in segments):
            is_package = planned.name == "__init__.py"
            relative = segments[:-1] if is_package else segments
            module = ".".join((ancestor.module, *relative))
            info = ctx.model.planned_info(module, is_package=is_package)
            return Target(
                TargetKind.MODULE,
                info.feature if info else None,
                module,
                path,
                planned=True,
            )
    return None


def _package_at(ctx: AnalysisContext, path: str) -> PackageDir | None:
    return next(
        (entry for entry in ctx.files.packages.values() if entry.path == path), None
    )
