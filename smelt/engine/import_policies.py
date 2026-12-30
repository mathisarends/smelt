from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from smelt.config.patterns import module_matches

if TYPE_CHECKING:
    from collections.abc import Callable

    from smelt.analysis.context import AnalysisContext, StartupLoad
    from smelt.config.architecture import ArchitectureConfig


_NAMED_ENTRIES = 4


@dataclass(frozen=True, slots=True)
class ImportPolicies:
    _extras: tuple[_OptionalExtra, ...] = ()
    _symbols: tuple[_Access, ...] = ()
    _entries: tuple[_Access, ...] = ()
    _reserved: tuple[_Reserved, ...] = ()
    _module: str | None = None
    _startup: tuple[StartupLoad, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "optional_imports": {
                policy.extra: {
                    "entries": list(policy.entries),
                    "imports": list(policy.imports),
                }
                for policy in self._extras
            },
            "loaded_at_startup_by": [
                {
                    "entry": item.entry,
                    "extra": item.extra,
                    "imports": list(item.imports),
                }
                for item in self._startup
            ],
            "symbol_access": [item.to_json() for item in self._symbols],
            "public_by_consumer": [item.to_json() for item in self._entries],
            "reserved_libraries": {
                entry.module: {
                    "libraries": list(entry.libraries),
                    "source": entry.source,
                }
                for entry in self._reserved
            },
        }

    def lines(self) -> list[str]:
        extras = [extra for extra in self._extras if self._is_entry(extra)]
        own = [entry for entry in self._reserved if self._lists_module(entry)]
        lines = [
            f"Keep {', '.join(extra.entries)} loadable without extra {extra.extra} ({', '.join(extra.imports)})"
            for extra in extras
        ]
        lines.extend(self._startup_lines())
        for item in self._entries:
            allowed = ", ".join(item.allowed) or "(none)"
            lines.append(
                f"Entry points of {item.entry} for {item.consumer} ({item.source}, {item.key}): {allowed}"
            )
        for item in self._symbols:
            names = ", ".join(item.allowed) or "(none)"
            lines.append(
                f"{item.consumer} may import from {item.entry} ({item.source}, {item.key}): {names}"
            )
        lines.extend(
            f"Libraries reserved for {entry.module} ({entry.source}): {', '.join(entry.libraries)}"
            for entry in own
        )
        concerned = [extra for extra in self._extras if self._concerns(extra)]
        others = [
            _plural(len(self._reserved) - len(own), "library owner"),
            _plural(len(self._extras) - len(concerned), "optional extra"),
        ]
        unrelated = [count for count in others if not count.startswith("0 ")]
        if unrelated:
            lines.append(
                f"{' and '.join(unrelated)} declared elsewhere (--format json lists them)"
            )
        return lines

    def _concerns(self, extra: _OptionalExtra) -> bool:
        return self._is_entry(extra) or any(
            item.extra == extra.extra for item in self._startup
        )

    def _is_entry(self, extra: _OptionalExtra) -> bool:
        return self._module is None or self._module in extra.entries

    def _lists_module(self, entry: _Reserved) -> bool:
        return self._module is None or module_matches(
            f"{entry.module}.**", self._module
        )

    def _startup_lines(self) -> list[str]:
        if not self._startup:
            return []
        entries = list(dict.fromkeys(item.entry for item in self._startup))
        extras = dict.fromkeys(
            f"{item.extra} ({', '.join(item.imports)})" for item in self._startup
        )
        named = ", ".join(entries[:_NAMED_ENTRIES])
        if len(entries) > _NAMED_ENTRIES:
            named += (
                f" and {_plural(len(entries) - _NAMED_ENTRIES, 'more entry point')}"
            )
        return [
            f"Loaded at startup by {named}",
            f"  Keep out of eager imports: {', '.join(extras)}",
        ]


def import_policies(
    ctx: AnalysisContext,
    module: str | None,
    root: ArchitectureConfig,
    *,
    architecture_key: str,
    source: Callable[[str], str],
) -> ImportPolicies:
    return ImportPolicies(
        tuple(
            _OptionalExtra(
                extra, tuple(root.optional_entries(extra)), tuple(policy.imports)
            )
            for extra, policy in root.optional_imports.items()
        ),
        _symbol_access(ctx, module, source),
        _entry_access(ctx, module, source),
        tuple(
            _Reserved(key, libraries, source(f"{architecture_key}.third_party.{key}"))
            for key, libraries in ctx.config.architecture.module_libraries()
        ),
        module,
        tuple(load for load in ctx.startup_loads if load.reaches(module)),
    )


@dataclass(frozen=True, slots=True)
class _Reserved:
    module: str
    libraries: tuple[str, ...]
    source: str


@dataclass(frozen=True, slots=True)
class _Access:
    entry: str
    consumer: str
    allowed: tuple[str, ...]
    key: str
    source: str

    def to_json(self) -> dict[str, Any]:
        return {
            "entry": self.entry,
            "consumer": self.consumer,
            "allowed": list(self.allowed),
            "source": self.source,
            "key": self.key,
        }


@dataclass(frozen=True, slots=True)
class _OptionalExtra:
    extra: str
    entries: tuple[str, ...]
    imports: tuple[str, ...]


def _entry_access(
    ctx: AnalysisContext, module: str | None, source: Callable[[str], str]
) -> tuple[_Access, ...]:
    access = []
    for contract in ctx.contracts.resolved:
        member, separator, name = contract.name.rpartition(":")
        prefix = f"members.{member}." if separator else ""
        for selector, entries in contract.spec.public_by_consumer.items():
            if (
                module
                and module != contract.package
                and not module_matches(selector, module)
            ):
                continue
            key = f"{prefix}architecture.packages.{name}.public_by_consumer.{selector}"
            access.append(
                _Access(
                    contract.package,
                    selector,
                    tuple(contract.qualify(entry) for entry in entries),
                    key=key,
                    source=source(key),
                )
            )
    return tuple(access)


def _symbol_access(
    ctx: AnalysisContext, module: str | None, source: Callable[[str], str]
) -> tuple[_Access, ...]:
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
                    _Access(
                        entry,
                        consumer,
                        tuple(names),
                        key=key,
                        source=source(key),
                    )
                )
    return tuple(access)


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"
