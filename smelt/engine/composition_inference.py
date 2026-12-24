from __future__ import annotations

import re
from collections import deque
from typing import TYPE_CHECKING, Self

from smelt.analysis.symbols import read_symbols, resolve_dotted
from smelt.model import is_within

from .inferred_config import CompositionCandidate

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.analysis.symbols import ModuleSymbols, Namespace

    from .inferred_config import InferredConfig

type Node = tuple[str, str | None]
type Trace = dict[Node, Node | None]

_TRACE_LIMIT = 2000
_SERVER_TARGET = re.compile(r"([A-Za-z_][\w.]*):([A-Za-z_]\w*)")


class PackageSymbols:
    def __init__(
        self, packages: list[Path], symbols: dict[Path, ModuleSymbols | None]
    ) -> None:
        self.packages = packages
        self._symbols = symbols
        self._namespaces: dict[str, Namespace | None] = {}

    @classmethod
    def read(cls, packages: list[Path]) -> Self:
        files: list[tuple[Path, str]] = []
        for package in packages:
            for path in sorted(package.rglob("*.py")):
                parts = path.relative_to(package.parent).with_suffix("").parts
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                files.append((path, ".".join(parts)))
        return cls(packages, read_symbols(files))

    def reference(self, root: str, module: str) -> str | None:
        if module in self.module_imports(root):
            return "imports"
        for target in self._server_targets(root):
            if target.split(":")[0] == module:
                return f'serves "{target}" from'
        return None

    def module_imports(self, module: str) -> set[str]:
        path = self.module_file(module)
        if path is None:
            return set()
        parent = module if path.name == "__init__.py" else module.rsplit(".", 1)[0]
        return self.file_imports(path, parent)

    def module_file(self, module: str) -> Path | None:
        first, *rest = module.split(".")
        for package in self.packages:
            if package.name == first:
                candidate = package.joinpath(*rest)
                if candidate.with_suffix(".py").is_file():
                    return candidate.with_suffix(".py")
                if (candidate / "__init__.py").is_file():
                    return candidate / "__init__.py"
        return None

    def file_imports(self, path: Path, package: str) -> set[str]:
        return _imports(self._symbols.get(path), package)

    def reaches(self, name: str, targets: list[str]) -> bool:
        seen: set[str] = set()

        def visit(module: str, depth: int) -> bool:
            if _within_any(module, targets):
                return True
            path = self.module_file(module)
            is_package = path is not None and path.name == "__init__.py"
            if depth == 0 or not is_package or module in seen:
                return False
            seen.add(module)
            return any(
                visit(imported, depth - 1)
                for imported in sorted(self.module_imports(module))
                if _within_any(imported, [module])
            )

        return visit(name, 3)

    def trace(self, root: str) -> Trace:
        start: Node = (root, None)
        parents: Trace = {start: None}
        namespace = self._namespace(root)
        if namespace is None:
            return parents
        queue: deque[Node] = deque()
        for local in sorted(namespace.defined | namespace.imported.keys()):
            node = (
                resolve_dotted(namespace.imported[local], self._namespace)
                if local in namespace.imported
                else (root, local)
            )
            if node is not None and node not in parents:
                parents[node] = start
                queue.append(node)
        while queue and len(parents) < _TRACE_LIMIT:
            module, name = queue.popleft()
            namespace = self._namespace(module)
            if namespace is None or name is None:
                continue
            for head, *rest in namespace.references.get(name, ()):
                target: Node | None = None
                if head in namespace.defined:
                    target = (module, head)
                elif head in namespace.imported:
                    dotted = ".".join([namespace.imported[head], *rest])
                    target = resolve_dotted(dotted, self._namespace)
                if target is not None and target not in parents:
                    parents[target] = (module, name)
                    queue.append(target)
        return parents

    def _namespace(self, module: str) -> Namespace | None:
        if module not in self._namespaces:
            path = self.module_file(module)
            found = None if path is None else self._symbols.get(path)
            self._namespaces[module] = None if found is None else found.namespace
        return self._namespaces[module]

    def _server_targets(self, module: str) -> list[str]:
        path = self.module_file(module)
        found = None if path is None else self._symbols.get(path)
        if found is None:
            return []
        return [
            value
            for value in found.strings
            if (match := _SERVER_TARGET.fullmatch(value))
            and self.module_file(match.group(1)) is not None
        ]


def infer_app_factories(inferred: InferredConfig, symbols: PackageSymbols) -> None:
    roots = list(inferred.composition_root)
    targets = [*roots, *inferred.wiring]
    for package in symbols.packages:
        for path in sorted(package.glob("*.py")):
            module = f"{package.name}.{path.stem}"
            if path.stem == "__init__" or module in roots or module in inferred.shared:
                continue
            referred = next(
                (
                    (root, how)
                    for root in roots
                    if (how := symbols.reference(root, module)) is not None
                ),
                None,
            )
            if referred is None:
                continue
            imports = symbols.file_imports(path, package.name)
            reached = _first_hit(symbols.trace(module), targets) or next(
                (
                    f"{name}, which re-exports wiring"
                    for name in sorted(imports)
                    if symbols.reaches(name, targets)
                ),
                None,
            )
            if reached is None:
                continue
            root, how = referred
            inferred.composition_root.append(module)
            inferred.evidence[module] = f"{root} {how} it; {reached}"


def infer_assemblies(
    inferred: InferredConfig, symbols: PackageSymbols
) -> dict[str, Trace]:
    traces: dict[str, Trace] = {}
    for root in list(inferred.composition_root):
        parents = symbols.trace(root)
        traces[root] = parents
        for node, parent in parents.items():
            if parent is None or not _within_any(node[0], inferred.wiring):
                continue
            module = parent[0]
            path = symbols.module_file(module)
            taken = [*inferred.composition_root, *inferred.wiring, *inferred.shared]
            if path is None or path.name == "__init__.py" or _within_any(module, taken):
                continue
            inferred.wiring.append(module)
            inferred.evidence[module] = " → ".join(_chain(parents, node))
    inferred.wiring.sort()
    return traces


def infer_candidates(
    inferred: InferredConfig,
    traces: dict[str, Trace],
    *,
    symbols: PackageSymbols,
    modules: set[str],
) -> None:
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
            sibling_of_root = (
                package.count(".") == 1 and package.split(".")[0] == root.split(".")[0]
            )
            if (
                not sibling_of_root
                or _within_any(package, classified)
                or package in found
            ):
                continue
            found[package] = _chain(parents, node)
    if not found:
        return
    ordered = sorted(modules)
    roots = set(inferred.composition_root)
    for package, path in found.items():
        importers = {
            module
            for module in ordered
            if not is_within(module, package)
            and any(is_within(name, package) for name in symbols.module_imports(module))
        }
        others = sorted(importers - roots)
        reason = (
            f"also imported by {', '.join(others[:3])}"
            if others
            else "only the composition root imports it"
        )
        confidence = "low" if others else "medium"
        inferred.candidates.append(
            CompositionCandidate(package, tuple(path), confidence, reason)
        )


def _first_hit(parents: Trace, targets: list[str]) -> str | None:
    for node, parent in parents.items():
        if parent is not None and _within_any(node[0], targets):
            return " → ".join(_chain(parents, node))
    return None


def _chain(parents: Trace, node: Node) -> list[str]:
    labels: list[str] = []
    current: Node | None = node
    while current is not None:
        module, name = current
        labels.append(f"{module}.{name}" if name else module)
        current = parents.get(current)
    return list(reversed(labels))


def _within_any(module: str, packages: list[str]) -> bool:
    return any(is_within(module, package) for package in packages)


def _imports(symbols: ModuleSymbols | None, package: str) -> set[str]:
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
