"""The import permissions and startup constraints shown by context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from smelt.config.patterns import module_matches

if TYPE_CHECKING:
    from collections.abc import Callable

    from smelt.analysis.context import AnalysisContext
    from smelt.config.models import ArchitectureConfig


@dataclass(frozen=True, slots=True)
class ImportPolicies:
    _extras: tuple[_OptionalExtra, ...] = ()
    _symbols: tuple[_SymbolAccess, ...] = ()
    _importers: tuple[_Importers, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "optional_imports": {
                policy.extra: {
                    "entries": list(policy.entries),
                    "imports": list(policy.imports),
                }
                for policy in self._extras
            },
            "symbol_access": [
                {
                    "entry": item.entry,
                    "consumer": item.consumer,
                    "allowed": list(item.allowed),
                    "source": item.source,
                    "key": item.key,
                }
                for item in self._symbols
            ],
            "importers": {
                policy.dependency: {
                    "source": policy.source,
                    "reason": policy.reason,
                    "only": list(policy.only),
                }
                for policy in self._importers
            },
        }

    def lines(self) -> list[str]:
        lines = [
            f"Keep {', '.join(extra.entries)} loadable without extra {extra.extra} ({', '.join(extra.imports)})"
            for extra in self._extras
        ]
        for item in self._symbols:
            names = ", ".join(item.allowed) or "(none)"
            lines.append(
                f"{item.consumer} may import from {item.entry} ({item.source}, {item.key}): {names}"
            )
        for policy in self._importers:
            allowed = ", ".join(policy.only) or "(none)"
            lines.append(
                f"Direct importers of {policy.dependency} ({policy.source}): {allowed}"
            )
            if policy.reason:
                lines.append(f"  {policy.reason}")
        return lines


def import_policies(
    ctx: AnalysisContext,
    module: str | None,
    root: ArchitectureConfig,
    *,
    source: Callable[[str], str],
) -> ImportPolicies:
    return ImportPolicies(
        tuple(
            _OptionalExtra(extra, tuple(policy.entries), tuple(policy.imports))
            for extra, policy in root.optional_imports.items()
        ),
        _symbol_access(ctx, module, source),
        tuple(
            _Importers(
                name,
                tuple(policy.only),
                policy.reason,
                source=source(f"architecture.importers.{name}.only"),
            )
            for name, policy in root.importers.items()
        ),
    )


@dataclass(frozen=True, slots=True)
class _Importers:
    dependency: str
    only: tuple[str, ...]
    reason: str | None
    source: str


@dataclass(frozen=True, slots=True)
class _SymbolAccess:
    entry: str
    consumer: str
    allowed: tuple[str, ...]
    key: str
    source: str


@dataclass(frozen=True, slots=True)
class _OptionalExtra:
    extra: str
    entries: tuple[str, ...]
    imports: tuple[str, ...]


def _symbol_access(
    ctx: AnalysisContext, module: str | None, source: Callable[[str], str]
) -> tuple[_SymbolAccess, ...]:
    access = []
    for contract in ctx.contracts.resolved:
        member, separator, name = contract.name.rpartition(":")
        prefix = f"members.{member}." if separator else ""
        for relative, consumers in contract.spec.symbols.items():
            entry = contract.qualify(relative)
            for consumer, names in consumers.items():
                if module and module != entry and not module_matches(consumer, module):
                    continue
                key = f"{prefix}architecture.packages.{name}.symbols.{relative}.{consumer}"
                access.append(
                    _SymbolAccess(
                        entry,
                        consumer,
                        tuple(names),
                        key=key,
                        source=source(key),
                    )
                )
    return tuple(access)
