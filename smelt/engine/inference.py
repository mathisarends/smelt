from __future__ import annotations

import re
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import ValidationError

from smelt.analysis.symbols import read_symbols, resolve_dotted
from smelt.analysis.workspace import WorkspaceMember, import_root, workspace_members
from smelt.config.discovery import IGNORED_DIRS, child_packages, has_python
from smelt.config.models import SmeltConfig
from smelt.config.patterns import module_matches, module_prefixes
from smelt.diagnostics.violation import Category
from smelt.engine.mirror_inference import DEFAULT_MIRROR, MirrorGuess, infer_mirror
from smelt.rules.registry import build_rule_set

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from smelt.analysis.symbols import Loader, ModuleSymbols, Namespace
_STARTER_RULES = {
    "layout/definition-order",
    "idioms/bundled-instance-assignment",
    "visibility/prefer-private-symbol",
    "tests/missing-outcome-check",
    "tests/vacuous-assertion",
    "tests/unbounded-wait",
    "tests/missing-await-assertion",
}


# layer -> directory names, most conventional first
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
# root-level modules every layer may read: settings, logging setup
_SHARED_MODULES = ("settings", "config", "env", "logging_config", "_logging")
# central packages next to the features, by the layer they usually belong to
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


@dataclass(slots=True)
class InferredLayer:
    name: str
    path: str
    may_depend_on: list[str]


@dataclass(slots=True)
class CompositionCandidate:
    """A package that may belong to the composition root; proposed, not applied."""

    module: str
    chain: list[str]  # how the composition root reaches it
    confidence: str  # medium: only the root imports it; low: others do too
    reason: str


@dataclass(slots=True)
class InferredConfig:
    root_packages: list[str]
    source_roots: list[str]
    test_roots: list[str]
    features_root: str | None = None
    features_pattern: str | None = None
    features: list[str] = field(default_factory=list)
    shared: list[str] = field(default_factory=list)
    composition_root: list[str] = field(default_factory=list)
    wiring: list[str] = field(default_factory=list)
    modules: dict[str, str] = field(default_factory=dict)
    unclassified_roots: list[str] = field(default_factory=list)
    mirror: MirrorGuess | None = None
    layers: list[InferredLayer] = field(default_factory=list)
    layer_gaps: tuple[str, ...] = ()
    members: list[WorkspaceMember] = field(default_factory=list)
    # composition root or wiring module -> why init put it there
    evidence: dict[str, str] = field(default_factory=dict)
    candidates: list[CompositionCandidate] = field(default_factory=list)

    @property
    def has_features(self) -> bool:
        return self.features_root is not None or self.features_pattern is not None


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
    test_roots = [name for name in ("tests", "test") if (root / name).is_dir()]
    test_roots.extend(
        (member / name).relative_to(root).as_posix()
        for member in member_roots
        for name in ("tests", "test")
        if (member / name).is_dir()
    )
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
    symbols = _read_symbols(packages)
    _infer_app_factories(inferred, packages, symbols=symbols)
    traces = _infer_assemblies(inferred, packages, symbols=symbols)
    _infer_central_modules(inferred, packages)
    _infer_candidates(inferred, packages, traces, symbols=symbols)
    inferred.wiring = _wiring_patterns(inferred.wiring, _all_modules(packages))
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
    layer_names = {alias for aliases in _LAYER_ALIASES.values() for alias in aliases}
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
    counts: Counter[str] = Counter(
        child.name for container in containers for child in child_packages(container)
    )
    found: dict[str, str] = {}
    for name, aliases in _LAYER_ALIASES.items():
        count, _, alias = max(
            (counts[alias], -index, alias) for index, alias in enumerate(aliases)
        )
        if count > 0:
            found[name] = alias
    inferred.layers = [
        InferredLayer(name, path, _dependencies(name, found))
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


def _infer_app_factories(
    inferred: InferredConfig, packages: list[Path], *, symbols: _Symbols
) -> None:
    """Root-level modules between the entry point and the wiring, like ``app.py``.

    A module counts when a composition root refers to it, by import or as a
    ``"backend.app:app"`` server target, and it reaches a composition root or
    wiring module itself: it assembles the app and is part of the root. Package
    facades count as the wiring they re-export: ``app.py`` importing
    ``backend.features``, whose ``__init__`` collects the feature providers.
    """
    load = _loader(packages, symbols=symbols)
    roots = list(inferred.composition_root)
    targets = [*roots, *inferred.wiring]
    for package in packages:
        for path in sorted(package.glob("*.py")):
            module = f"{package.name}.{path.stem}"
            if path.stem == "__init__" or module in roots or module in inferred.shared:
                continue
            referred = next(
                (
                    (root, how)
                    for root in roots
                    if (how := _reference(packages, root, module, symbols=symbols))
                    is not None
                ),
                None,
            )
            if referred is None:
                continue
            imports = _imports(symbols.get(path), package.name)
            reached = _first_hit(_trace(load, module), targets) or next(
                (
                    f"{name}, which re-exports wiring"
                    for name in sorted(imports)
                    if _reaches(packages, name, targets, symbols=symbols)
                ),
                None,
            )
            if reached is None:
                continue
            root, how = referred
            inferred.composition_root.append(module)
            inferred.evidence[module] = f"{root} {how} it; {reached}"


def _infer_assemblies(
    inferred: InferredConfig, packages: list[Path], *, symbols: _Symbols
) -> dict[str, dict[_Node, _Node | None]]:
    """Modules that assemble wiring for the composition root become wiring too.

    From each composition root, the names it imports are followed to where they are
    defined and on through the names those definitions use: ``app.py`` imports
    ``FEATURES`` from the features facade, which lists ``telegram.feature``, defined
    in ``telegram/feature.py`` from ``TelegramProvider`` in ``telegram/di.py``. A
    module (not a facade) whose definition refers to wiring builds the app from it,
    as the wiring itself does. Merely importing a framework type is no assembly.
    """
    load = _loader(packages, symbols=symbols)
    traces: dict[str, dict[_Node, _Node | None]] = {}
    for root in list(inferred.composition_root):
        parents = _trace(load, root)
        traces[root] = parents
        for node, parent in parents.items():
            if parent is None or not _within_any(node[0], inferred.wiring):
                continue
            module = parent[0]
            path = _module_file(packages, module)
            taken = [*inferred.composition_root, *inferred.wiring, *inferred.shared]
            if path is None or path.name == "__init__.py" or _within_any(module, taken):
                continue
            inferred.wiring.append(module)
            inferred.evidence[module] = " → ".join(_chain(parents, node))
    inferred.wiring.sort()
    return traces


def _infer_candidates(
    inferred: InferredConfig,
    packages: list[Path],
    traces: dict[str, dict[_Node, _Node | None]],
    *,
    symbols: _Symbols,
) -> None:
    """Unclassified packages the composition root uses: proposed, not applied.

    ``app.py`` mounting ``backend.rpc.feature`` suggests that ``backend.rpc`` belongs
    to the root too, but it may also be an ordinary package missing a layer.
    """
    container = (
        inferred.features_root or (inferred.features_pattern or "").rsplit(".", 1)[0]
    )
    classified = [
        *inferred.shared,
        *inferred.composition_root,
        *inferred.wiring,
        *inferred.modules,
        *([container] if container else []),
    ]
    found: dict[str, list[str]] = {}
    for root, parents in traces.items():
        for node in parents:
            package = ".".join(node[0].split(".")[:2])
            if (
                package.count(".") != 1
                or package.split(".")[0] != root.split(".")[0]
                or _within_any(package, classified)
                or package in found
            ):
                continue
            found[package] = _chain(parents, node)
    if not found:
        return
    modules = sorted(_all_modules(packages))
    roots = set(inferred.composition_root)
    for package, chain in found.items():
        importers = {
            module
            for module in modules
            if not _within_any(module, [package])
            and any(
                _within_any(name, [package])
                for name in _module_imports(packages, module, symbols=symbols)
            )
        }
        others = sorted(importers - roots)
        reason = (
            f"also imported by {', '.join(others[:3])}"
            if others
            else "only the composition root imports it"
        )
        confidence = "low" if others else "medium"
        inferred.candidates.append(
            CompositionCandidate(package, chain, confidence, reason)
        )


def _infer_central_modules(inferred: InferredConfig, packages: list[Path]) -> None:
    """Map packages beside the features to a layer by their name."""
    if not inferred.has_features:
        return
    layers = {layer.name for layer in inferred.layers}
    container = (
        inferred.features_root or (inferred.features_pattern or "").rsplit(".", 1)[0]
    )
    taken = [*inferred.shared, *inferred.composition_root]
    for package in packages:
        if not _within_any(container, [package.name]):
            inferred.unclassified_roots.append(package.name)
            continue
        for child in child_packages(package):
            module = f"{package.name}.{child.name}"
            if _within_any(container, [module]) or _within_any(module, taken):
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
    """Collapse ``a.x.di`` and ``a.y.di`` into ``a.*.di`` when it matches only wiring."""
    remaining = sorted(modules)
    patterns: list[str] = []
    while remaining:
        parts = remaining[0].split(".")
        best: tuple[str, list[str]] | None = None
        for index in range(1, len(parts)):
            pattern = ".".join([*parts[:index], "*", *parts[index + 1 :]])
            group = [m for m in remaining if module_matches(pattern, m)]
            exact = all(m in modules for m in known if module_matches(pattern, m))
            if len(group) > 1 and exact and (best is None or len(group) > len(best[1])):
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


def _reaches(
    packages: list[Path],
    name: str,
    targets: list[str],
    *,
    symbols: _Symbols,
) -> bool:
    """``name`` is one of ``targets`` or a package facade re-exporting one."""
    seen: set[str] = set()

    def visit(module: str, depth: int) -> bool:
        if _within_any(module, targets):
            return True
        path = _module_file(packages, module)
        if depth == 0 or path is None or path.name != "__init__.py" or module in seen:
            return False
        seen.add(module)
        return any(
            visit(imported, depth - 1)
            for imported in sorted(_module_imports(packages, module, symbols=symbols))
            if _within_any(imported, [module])
        )

    return visit(name, 3)


def _reference(
    packages: list[Path], root: str, module: str, *, symbols: _Symbols
) -> str | None:
    """How ``root`` refers to ``module``: an import or a ``"module:attr"`` string."""
    if module in _module_imports(packages, root, symbols=symbols):
        return "imports"
    for target in _server_targets(packages, root, symbols=symbols):
        if target.split(":")[0] == module:
            return f'serves "{target}" from'
    return None


def _server_targets(
    packages: list[Path], module: str, *, symbols: _Symbols
) -> list[str]:
    """``"backend.app:app"`` strings naming a first-party module, as uvicorn takes them."""
    path = _module_file(packages, module)
    found = None if path is None else symbols.get(path)
    if found is None:
        return []
    return [
        value
        for value in found.strings
        if (match := _SERVER_TARGET.fullmatch(value))
        and _module_file(packages, match.group(1)) is not None
    ]


def _module_imports(
    packages: list[Path], module: str, *, symbols: _Symbols
) -> set[str]:
    """Absolute names ``module`` imports; relative ones resolved from its package."""
    path = _module_file(packages, module)
    if path is None:
        return set()
    parent = module if path.name == "__init__.py" else module.rsplit(".", 1)[0]
    return _imports(symbols.get(path), parent)


def _module_file(packages: list[Path], module: str) -> Path | None:
    first, *rest = module.split(".")
    for package in packages:
        if package.name == first:
            candidate = package.joinpath(*rest)
            if candidate.with_suffix(".py").is_file():
                return candidate.with_suffix(".py")
            if (candidate / "__init__.py").is_file():
                return candidate / "__init__.py"
    return None


type _Node = tuple[str, str | None]
# Each first-party module file's symbols, None for one that does not parse.
type _Symbols = Mapping[Path, ModuleSymbols | None]
LOCAL_SCHEMA = ".smelt.schema.json"
# Symbols followed from one composition root; plenty for hundreds of features.
_TRACE_LIMIT = 2000
_SERVER_TARGET = re.compile(r"([A-Za-z_][\w.]*):([A-Za-z_]\w*)")


def render_config(
    inferred: InferredConfig,
    *,
    maintainability: bool = False,
    schema: str = LOCAL_SCHEMA,
) -> str:
    """Render the starter config; ``schema`` is the editor schema its modeline names."""
    out = [
        modeline(schema),
        "# Python guardrails for smelt. Reference: `smelt config schema`,",
        "# rule details: `smelt explain <rule>`.",
        "version: 2",
    ]
    out.extend(
        [
            "",
            "project:",
            f"  source_roots: {_list(inferred.source_roots)}",
            f"  # root_packages: {_list(inferred.root_packages)}  # discovered from source_roots",
            f"  test_roots: {_list(inferred.test_roots)}",
            '  # exclude: ["**/migrations/**"]',
        ]
    )
    out.extend(
        f"  # not analyzed: workspace member {member.path} ({member.skipped})"
        for member in inferred.members
        if member.skipped
    )
    if not maintainability or inferred.layers:
        out.extend(["", "architecture:"])
        out.extend(_architecture(inferred))
    out.extend(
        [
            "",
            "# Optional naming convention:",
            "# style:",
            "#   forbidden_names: [utils, helpers]",
            "",
            "tests:",
            f"  layout: {inferred.mirror.draft_layout if inferred.mirror else 'none'}",
        ]
    )
    if inferred.mirror is not None and inferred.mirror.pattern != DEFAULT_MIRROR:
        out.append(f'  mirror: "{inferred.mirror.pattern}"')
    if inferred.mirror is not None:
        guess = inferred.mirror
        out.append(
            f"  # {guess.mirrored} of {guess.total} test files match this mirror pattern; review before enforcing it."
        )
    policies = policy_rules(yaml.safe_load("\n".join(out)))
    if maintainability:
        out.extend(["", *maintainability_rules(policies)])
    else:
        out.extend(["", *_rules_block(policies)])
    out.extend(
        [
            "",
            "# Adopt incrementally: `smelt debt` records today's findings.",
            "# debt: .smelt/debt.json",
        ]
    )
    return "\n".join(out) + "\n"


def modeline(schema: str = LOCAL_SCHEMA) -> str:
    """The comment that associates a config with its editor schema."""
    return f"# yaml-language-server: $schema={schema}"


def policy_rules(*drafts: Mapping[str, Any]) -> list[str]:
    """Rules entries for the policies the drafts declare; a policy enables nothing itself."""
    configs = []
    for draft in drafts:
        try:
            configs.append(
                SmeltConfig.model_validate({"version": 2, "project": {}, **draft})
            )
        except ValidationError:
            continue
    return [
        f"{rule.name}: {rule.default_severity.value}"
        for rule in build_rule_set(lazy=True).rules
        if (activation := getattr(rule, "activation", None)) is not None
        and not getattr(rule, "enabled_by_default", False)
        and any(activation.matches(config) for config in configs)
    ]


def maintainability_rules(policies: Sequence[str] = ()) -> list[str]:
    """Render a fixed list of named starter choices using current catalog metadata."""
    catalog = build_rule_set(lazy=True).rules
    lines = [
        "# Each named check is explicit; review the commented checks before enabling them.",
        "rules:",
    ]
    if policies:
        lines.extend(
            ["  # checks for the policies above", *(f"  {entry}" for entry in policies)]
        )
    enabled = {entry.split(":", 1)[0] for entry in policies}
    for family in Category:
        family_lines = []
        for rule in catalog:
            if rule.category is not family or rule.name in enabled:
                continue
            severity = rule.default_severity
            if rule.code in _STARTER_RULES:
                family_lines.append(f"  {rule.name}: {severity.value}")
            elif getattr(rule, "activation", None) is None and not getattr(
                rule, "enabled_by_default", False
            ):
                family_lines.append(f"  # {rule.name}: {severity.value}")
        if family_lines:
            lines.extend([f"  # {family.value}", *family_lines])
    return lines


def _rules_block(policies: Sequence[str]) -> list[str]:
    examples = (
        "architecture/import-cycle: error  # opt in to import-cycle detection",
        "architecture/unclassified-module: warning  # opt in to unclassified-module findings",
    )
    header = "# Enable individual checks by name: error | warning | hint | on | off"
    if not policies:
        return [header, "# rules:", *(f"#   {entry}" for entry in examples)]
    return [
        header,
        "rules:",
        *(f"  {entry}" for entry in policies),
        *(f"  # {entry}" for entry in examples),
    ]


def _read_symbols(packages: list[Path]) -> dict[Path, ModuleSymbols | None]:
    """Every first-party module's symbols, which the native core reads at once."""
    files: list[tuple[Path, str]] = []
    for package in packages:
        for path in sorted(package.rglob("*.py")):
            parts = path.relative_to(package.parent).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            files.append((path, ".".join(parts)))
    return read_symbols(files)


def _loader(packages: list[Path], *, symbols: _Symbols) -> Loader:
    cache: dict[str, Namespace | None] = {}

    def load(module: str) -> Namespace | None:
        if module not in cache:
            path = _module_file(packages, module)
            found = None if path is None else symbols.get(path)
            cache[module] = None if found is None else found.namespace
        return cache[module]

    return load


def _trace(load: Loader, root: str) -> dict[_Node, _Node | None]:
    """Every symbol ``root`` uses, and those their definitions use, by first referrer.

    Each symbol is visited once and the walk stops at ``_TRACE_LIMIT``, so cycles
    and huge graphs end.
    """
    start: _Node = (root, None)
    parents: dict[_Node, _Node | None] = {start: None}
    namespace = load(root)
    if namespace is None:
        return parents
    queue: deque[_Node] = deque()
    for local in sorted(namespace.defined | namespace.imported.keys()):
        node = (
            resolve_dotted(namespace.imported[local], load)
            if local in namespace.imported
            else (root, local)
        )
        if node is not None and node not in parents:
            parents[node] = start
            queue.append(node)
    while queue and len(parents) < _TRACE_LIMIT:
        module, name = queue.popleft()
        namespace = load(module)
        if namespace is None or name is None:
            continue
        for head, *rest in namespace.references.get(name, ()):
            target: _Node | None = None
            if head in namespace.defined:
                target = (module, head)
            elif head in namespace.imported:
                dotted = ".".join([namespace.imported[head], *rest])
                target = resolve_dotted(dotted, load)
            if target is not None and target not in parents:
                parents[target] = (module, name)
                queue.append(target)
    return parents


def _first_hit(parents: dict[_Node, _Node | None], targets: list[str]) -> str | None:
    """The first traced module among ``targets``, with the chain that leads there."""
    for node, parent in parents.items():
        if parent is not None and _within_any(node[0], targets):
            return " → ".join(_chain(parents, node))
    return None


def _chain(parents: dict[_Node, _Node | None], node: _Node) -> list[str]:
    """``backend.app → backend.features.FEATURES → … → telegram.di.TelegramProvider``."""
    labels: list[str] = []
    current: _Node | None = node
    while current is not None:
        module, name = current
        labels.append(f"{module}.{name}" if name else module)
        current = parents.get(current)
    return list(reversed(labels))


def _imports(symbols: ModuleSymbols | None, package: str) -> set[str]:
    """Absolute names a module directly inside ``package`` imports."""
    if symbols is None:
        return set()
    found: set[str] = set()
    for statement in symbols.imports:
        if not statement.from_import:
            found.update(statement.names)
            continue
        base = statement.module or ""
        if statement.level:
            parent = package.rsplit(".", statement.level - 1)[0]
            base = f"{parent}.{base}" if base else parent
        found.add(base)
        found.update(f"{base}.{name}" for name in statement.names)
    return found


def _within_any(module: str, packages: list[str]) -> bool:
    return any(
        module == package or module.startswith(f"{package}.") for package in packages
    )


def _infer_wiring(inferred: InferredConfig, packages: list[Path]) -> None:
    for package in packages:
        for path in package.rglob("*.py"):
            relative = path.relative_to(package.parent)
            if any(part in IGNORED_DIRS for part in relative.parts):
                continue
            content = path.read_text(encoding="utf-8", errors="replace")
            if "from dishka import" not in content or not re.search(
                r"class\s+\w+\s*\(\s*Provider\b", content
            ):
                continue
            inferred.wiring.append(".".join(relative.with_suffix("").parts))
    inferred.wiring.sort()


def _architecture(inferred: InferredConfig) -> list[str]:
    out: list[str] = []
    if inferred.features_root is not None:
        out.append("  features:")
        out.append(
            f"    root: {inferred.features_root}  # every direct child package is a feature"
        )
    elif inferred.features_pattern is not None:
        out.append("  features:")
        out.append(f'    pattern: "{inferred.features_pattern}"')
    else:
        out.append("  # features:")
        out.append(
            "  #   root: myapp.features  # every direct child package is a feature"
        )
    if inferred.shared:
        out.append(
            f"  shared: {_list(inferred.shared)}  # importable everywhere; must not import features"
        )
    else:
        out.append("  # shared: [myapp.shared]")
    out.extend(_composition_lines(inferred))
    out.extend(_wiring_lines(inferred.wiring, inferred.evidence))
    out.extend(
        f"  # Assign {package} to the modules list of its intended layer."
        for package in inferred.unclassified_roots
    )
    out.append("")
    if inferred.layers:
        out.append("  layers:")
        for layer in inferred.layers:
            out.extend(
                [
                    f"    {layer.name}:",
                    f"      path: {layer.path}",
                    f"      may_depend_on: {_list(layer.may_depend_on)}",
                    "      third_party: allow  # review which frameworks this layer may use",
                ]
            )
            modules = _layer_modules(inferred.modules, layer.name)
            if modules:
                out.append(f"      modules: {_list(modules)}")
            if layer.name in ("domain", "application"):
                out.append(
                    "      # For a framework-free core: third_party: {default: deny, allow: [pydantic]}"
                )
    else:
        out.extend(
            [
                "  # layers:",
                "  #   domain:",
                "  #     path: domain",
                "  #     may_depend_on: []",
                "  #   application:",
                "  #     path: application",
                "  #     may_depend_on: [domain]",
            ]
        )
    if inferred.has_features:
        out.extend(["  cross_feature:", "    default: deny", *_allow_lines(inferred)])
    out.extend(
        [
            "  import_graph:",
            "    transitive: false  # direct imports only; true checks all reachable architectural and third-party dependencies",
            "    type_checking: include",
        ]
    )
    return out


def _allow_lines(inferred: InferredConfig) -> list[str]:
    """No blanket layer pair: each feature relationship is declared on purpose."""
    layer = next(
        (
            name
            for name in ("application", "domain")
            if any(inferred_layer.name == name for inferred_layer in inferred.layers)
        ),
        inferred.layers[0].name if inferred.layers else None,
    )
    names = inferred.features or ["orders", "billing"]
    if layer is None or len(names) < 2:  # noqa: PLR2004 -- The example edge requires two distinct features.
        return ["    allow: []"]
    return [
        "    allow: []  # declare each feature relationship explicitly, e.g.:",
        f"    #   - from: {names[1]}.{layer}",
        f"    #     to: {names[0]}.{layer}",
    ]


def _composition_lines(inferred: InferredConfig) -> list[str]:
    roots = inferred.composition_root
    explained = any(root in inferred.evidence for root in roots)
    if not explained and not inferred.candidates:
        if roots:
            return [f"  composition_root: {_list(roots)}"]
        return ["  # composition_root: [myapp.bootstrap]"]
    out = ["  composition_root:"]
    for root in roots:
        if root in inferred.evidence:
            out.append(f"    # {inferred.evidence[root]}")
        out.append(f"    - {root}")
    for candidate in inferred.candidates:
        out.extend(
            [
                f"    # Candidate ({candidate.confidence} confidence, {candidate.reason}):",
                f"    # {' → '.join(candidate.chain)}",
                f"    # - {candidate.module}",
            ]
        )
    return out


def _wiring_lines(modules: list[str], evidence: dict[str, str]) -> list[str]:
    if not modules:
        return []
    out = ["  wiring:  # provider modules; they keep their feature and layer"]
    for module in modules:
        if module in evidence:
            out.append(f"    # assembles providers: {evidence[module]}")
        out.append(f"    - {module}")
    return out


def _layer_modules(bindings: dict[str, str], layer: str) -> list[str]:
    modules: list[str] = []
    for module, assigned in bindings.items():
        if assigned != layer:
            continue
        parents = module_prefixes(module.rpartition(".")[0])
        inherited = next(
            (bindings[parent] for parent in parents if parent in bindings), None
        )
        if inherited != assigned:
            modules.append(module)
    return modules


def _list(values: list[str]) -> str:
    return "[" + ", ".join(values) + "]"
