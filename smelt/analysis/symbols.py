from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from . import native
from .errors import AnalysisError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

_MAX_HOPS = 8


@dataclass(frozen=True, slots=True)
class Namespace:
    module: str
    imported: Mapping[str, str]
    defined: frozenset[str]
    references: Mapping[str, tuple[tuple[str, ...], ...]]


@dataclass(frozen=True, slots=True)
class ImportStatement:
    from_import: bool
    level: int
    module: str | None
    names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ModuleSymbols:
    namespace: Namespace
    imports: tuple[ImportStatement, ...]
    strings: tuple[str, ...]


type Loader = Callable[[str], Namespace | None]


def read_symbols(files: Sequence[tuple[Path, str]]) -> dict[Path, ModuleSymbols | None]:
    report: dict[str, Any] = native.request(
        "--internal-symbols",
        {
            "files": [
                {
                    "path": str(path),
                    "module": module,
                    "is_package": path.name == "__init__.py",
                }
                for path, module in files
            ]
        },
    )
    if "error" in report:
        raise AnalysisError(report["error"])
    symbols: dict[Path, ModuleSymbols | None] = {}
    for (path, module), found in zip(files, report["symbols"], strict=True):
        symbols[path] = _module_symbols(module, found) if found is not None else None
    return symbols


def resolve_dotted(qualified: str, load: Loader) -> tuple[str, str | None] | None:
    parts = qualified.split(".")
    end = next(
        (
            end
            for end in range(len(parts) - 1, 0, -1)
            if load(".".join(parts[:end])) is not None
        ),
        None,
    )
    if end is None:
        return (qualified, None) if load(qualified) is not None else None
    current: tuple[str, str | None] | None = (".".join(parts[:end]), None)
    for attribute in parts[end:]:
        if current is None or current[1] is not None:
            break
        current = _resolve_export(current[0], attribute, load)
    return current


def _module_symbols(module: str, found: dict[str, Any]) -> ModuleSymbols:
    references = {
        name: tuple(tuple(dotted) for dotted in dotted_names)
        for name, dotted_names in found["references"].items()
    }
    namespace = Namespace(
        module,
        MappingProxyType(found["imported"]),
        frozenset(found["defined"]),
        MappingProxyType(references),
    )
    imports = tuple(
        ImportStatement(
            from_import=entry["from"],
            level=entry["level"],
            module=entry["module"],
            names=tuple(entry["names"]),
        )
        for entry in found["imports"]
    )
    return ModuleSymbols(namespace, imports, tuple(found["strings"]))


def _resolve_export(
    module: str, name: str, load: Loader
) -> tuple[str, str | None] | None:
    seen: set[str] = set()
    while len(seen) < _MAX_HOPS and f"{module}.{name}" not in seen:
        seen.add(f"{module}.{name}")
        namespace = load(module)
        if namespace is None:
            return None
        if name in namespace.defined:
            return module, name
        target = namespace.imported.get(name) or f"{module}.{name}"
        if load(target) is not None:
            return target, None
        if target == f"{module}.{name}":
            return None
        module, _, name = target.rpartition(".")
        if not module:
            return None
    return None
