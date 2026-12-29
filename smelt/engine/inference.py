from __future__ import annotations

import json
import re
from collections import Counter
from importlib.resources import files
from itertools import chain, product
from typing import TYPE_CHECKING

from smelt.analysis.workspace import import_root, workspace_members
from smelt.config.discovery import IGNORED_DIRS, child_packages, has_python
from smelt.config.patterns import module_matches
from smelt.model import is_within

from .composition_inference import (
    PackageSymbols,
    infer_app_factories,
    infer_assemblies,
    infer_candidates,
)
from .inferred_config import InferredConfig, InferredLayer
from .mirror_inference import infer_mirror

if TYPE_CHECKING:
    from pathlib import Path


_LAYER_ALIASES: dict[str, tuple[str, ...]] = {
    "domain": ("domain", "entities"),
    "application": ("application", "use_cases", "usecases", "services"),
    "infrastructure": ("infrastructure", "infra", "adapters", "persistence"),
    "presentation": ("presentation", "api", "web", "http", "interfaces", "ui"),
}

_FEATURE_CONTAINERS = (
    "features",
    "modules",
    "domains",
    "contexts",
    "bounded_contexts",
    "components",
    "apps",
)
_SHARED_NAMES = ("shared", "common", "kernel", "shared_kernel")
_SHARED_MODULES = ("settings", "config", "env", "logging_config", "_logging")
_CENTRAL_NAMES: dict[str, tuple[str, ...]] = {
    "infrastructure": (
        "platform",
        "infrastructure",
        "infra",
        "adapters",
        "persistence",
        "database",
        "db",
        "storage",
    ),
    "presentation": ("presentation", "api", "web", "http", "interfaces"),
    "application": ("application", "services", "use_cases"),
    "domain": ("domain",),
}
_COMPOSITION_NAMES = (
    "bootstrap",
    "composition_root",
    "container",
    "containers",
    "di",
    "wiring",
    "main",
    "__main__",
    "lifespan",
)
_LAYER_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "domain": (),
    "application": ("domain",),
    "infrastructure": ("domain", "application"),
    "presentation": ("application", "domain"),
}


def infer_config(root: Path, *, include_members: bool = True) -> InferredConfig | None:
    declared = workspace_members(root)
    members = declared if include_members else []
    located = import_root(root)
    member_directories = {(root / member.path).resolve() for member in declared}
    packages = (
        [
            package
            for package in located.packages
            if package.resolve() not in member_directories
        ]
        if located
        else []
    )
    source_roots = (
        [located.base.relative_to(root).as_posix()] if located and packages else []
    )
    member_roots: list[Path] = []
    for member in members:
        if member.source_root is None:
            continue
        packages.extend(root / member.source_root / name for name in member.packages)
        source_roots.append(member.source_root)
        member_roots.append(root / member.path)
    if not packages:
        return None
    test_directories = (
        directory / name
        for directory, name in product((root, *member_roots), ("tests", "test"))
    )
    test_roots = [
        directory.relative_to(root).as_posix()
        for directory in test_directories
        if directory.is_dir()
    ]
    inferred = InferredConfig(
        root_packages=list(dict.fromkeys(p.name for p in packages)),
        source_roots=list(dict.fromkeys(source_roots)),
        test_roots=test_roots or ["tests"],
        members=members,
    )
    _infer_features(inferred, packages)
    containers = _layer_containers(inferred, packages)
    _infer_layers(inferred, containers)
    if inferred.has_features and not inferred.layers:
        inferred.features_root = inferred.features_pattern = None
        inferred.features = []
    _infer_special_modules(inferred, packages)
    _infer_wiring(inferred, packages)
    symbols = PackageSymbols.read(packages)
    infer_app_factories(inferred, symbols)
    traces = infer_assemblies(inferred, symbols)
    _infer_central_modules(inferred, packages)
    modules = _all_modules(packages)
    infer_candidates(inferred, traces, symbols=symbols, modules=modules)
    inferred.wiring = _wiring_patterns(inferred.wiring, modules)
    if inferred.layers:
        inferred.layer_gaps = _layer_gaps(inferred, containers, packages=packages)
    inferred.mirror = infer_mirror(root, inferred.test_roots, packages)
    return inferred


def _layer_gaps(
    inferred: InferredConfig, containers: list[Path], *, packages: list[Path]
) -> tuple[str, ...]:
    paths = {layer.path for layer in inferred.layers}
    exempt = [*inferred.shared, *inferred.composition_root, *inferred.wiring]
    gaps: set[str] = set()
    for container in containers:
        root = next(
            package for package in packages if container.is_relative_to(package)
        )
        children = [
            child for child in child_packages(container) if child.name not in paths
        ]
        if inferred.has_features:
            children.extend(
                path.with_suffix("")
                for path in container.glob("*.py")
                if path.name != "__init__.py"
            )
        for child in children:
            module = ".".join(child.relative_to(root.parent).parts)
            if not any(
                module == pattern
                or module.startswith(pattern + ".")
                or module_matches(pattern, module)
                for pattern in exempt
            ):
                gaps.add(module)
    return tuple(sorted(gaps))


def _infer_features(inferred: InferredConfig, packages: list[Path]) -> None:
    for package in packages:
        for depth_one in [package, *child_packages(package)]:
            for name in _FEATURE_CONTAINERS:
                candidate = depth_one / name
                children = child_packages(candidate)
                if children:
                    dotted = ".".join(candidate.relative_to(package.parent).parts)
                    inferred.features_root = dotted
                    inferred.features = [c.name for c in children]
                    return
    layer_names = set(chain.from_iterable(_LAYER_ALIASES.values()))
    for package in packages:
        layered = [
            child
            for child in child_packages(package)
            if child.name not in _SHARED_NAMES
            and len({c.name for c in child_packages(child)} & layer_names) >= 2  # noqa: PLR2004 -- Two recognized layers distinguish a layered feature from an ordinary package.
        ]
        if len(layered) >= 2:  # noqa: PLR2004 -- Infer a repeated layout only across multiple feature packages.
            inferred.features_pattern = f"{package.name}.{{feature}}"
            inferred.features = [child.name for child in layered]
            return


def _layer_containers(inferred: InferredConfig, packages: list[Path]) -> list[Path]:
    by_name = {p.name: p for p in packages}
    if inferred.features_root is not None:
        first, *rest = inferred.features_root.split(".")
        container = by_name[first].joinpath(*rest)
        return child_packages(container)
    if inferred.features_pattern is not None:
        root_name = inferred.features_pattern.split(".")[0]
        return [by_name[root_name] / name for name in inferred.features]
    return packages


def _infer_layers(inferred: InferredConfig, containers: list[Path]) -> None:
    children = chain.from_iterable(map(child_packages, containers))
    counts = Counter(child.name for child in children)
    found: dict[str, str] = {}
    for name, aliases in _LAYER_ALIASES.items():
        count, _, alias = max(
            (counts[alias], -index, alias) for index, alias in enumerate(aliases)
        )
        if count > 0:
            found[name] = alias
    inferred.layers = [
        InferredLayer(name, path, tuple(_dependencies(name, found)))
        for name, path in found.items()
    ]


def _dependencies(layer: str, found: dict[str, str]) -> list[str]:
    if layer == "presentation" and "application" not in found:
        return ["domain"] if "domain" in found else []
    return [dep for dep in _LAYER_DEPENDENCIES[layer] if dep in found]


def _infer_special_modules(inferred: InferredConfig, packages: list[Path]) -> None:
    for package in packages:
        for name in _SHARED_NAMES:
            if has_python(package / name):
                inferred.shared.append(f"{package.name}.{name}")
        for name in _COMPOSITION_NAMES:
            if (package / f"{name}.py").is_file() or has_python(package / name):
                inferred.composition_root.append(f"{package.name}.{name}")
        for name in _SHARED_MODULES:
            if (package / f"{name}.py").is_file():
                inferred.shared.append(f"{package.name}.{name}")


def _infer_central_modules(inferred: InferredConfig, packages: list[Path]) -> None:
    if not inferred.has_features:
        return
    layers = {layer.name for layer in inferred.layers}
    container = (
        inferred.features_root or (inferred.features_pattern or "").rsplit(".", 1)[0]
    )
    taken = [*inferred.shared, *inferred.composition_root]
    for package in packages:
        if not is_within(container, package.name):
            inferred.unclassified_roots.append(package.name)
            continue
        for child in child_packages(package):
            module = f"{package.name}.{child.name}"
            if is_within(container, module) or any(
                is_within(module, name) for name in taken
            ):
                continue
            if inferred.features_pattern and child.name in inferred.features:
                continue
            layer = next(
                (
                    name
                    for name, aliases in _CENTRAL_NAMES.items()
                    if child.name in aliases and name in layers
                ),
                None,
            )
            if layer is not None:
                inferred.modules[module] = layer


def _wiring_patterns(modules: list[str], known: set[str]) -> list[str]:
    remaining = sorted(modules)
    patterns: list[str] = []
    while remaining:
        parts = remaining[0].split(".")
        best: tuple[str, list[str]] | None = None
        for index in range(1, len(parts)):
            pattern = ".".join([*parts[:index], "*", *parts[index + 1 :]])
            group = [m for m in remaining if module_matches(pattern, m)]
            exact = all(m in modules for m in known if module_matches(pattern, m))
            larger = best is None or len(group) > len(best[1])
            if len(group) > 1 and exact and larger:
                best = (pattern, group)
        if best is None:
            patterns.append(remaining.pop(0))
            continue
        patterns.append(best[0])
        remaining = [m for m in remaining if m not in best[1]]
    return sorted(patterns)


def _all_modules(packages: list[Path]) -> set[str]:
    found: set[str] = set()
    for package in packages:
        for path in package.rglob("*.py"):
            parts = path.relative_to(package.parent).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            found.add(".".join(parts))
    return found


def _infer_wiring(inferred: InferredConfig, packages: list[Path]) -> None:
    providers = _wiring_bases()
    for package in packages:
        for path in package.rglob("*.py"):
            relative = path.relative_to(package.parent)
            if any(part in IGNORED_DIRS for part in relative.parts):
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            if not any(
                prefix in content and pattern.search(content)
                for prefix, pattern in providers
            ):
                continue
            inferred.wiring.append(".".join(relative.with_suffix("").parts))
    inferred.wiring.sort()


def _wiring_bases() -> list[tuple[str, re.Pattern[str]]]:
    bases = []
    for pack in files("smelt").joinpath("packs").iterdir():
        if pack.name.endswith(".json"):
            for name in json.loads(pack.read_text(encoding="utf-8")).get(
                "wiring_bases", ()
            ):
                module, _, symbol = name.rpartition(".")
                bases.append(
                    (
                        f"from {module} import",
                        re.compile(rf"class\s+\w+\s*\(\s*{re.escape(symbol)}\b"),
                    )
                )
    return bases
