"""The import permissions and startup constraints shown by context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from smelt.config.patterns import module_matches

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from smelt.analysis.context import AnalysisContext
    from smelt.config.architecture import ArchitectureConfig


# Startup entry points named in text; JSON lists every one.
_NAMED_ENTRIES = 4


@dataclass(frozen=True, slots=True)
class ImportPolicies:
    _extras: tuple[_OptionalExtra, ...] = ()
    _symbols: tuple[_SymbolAccess, ...] = ()
    _importers: tuple[_Importers, ...] = ()
    # The module the briefing describes; None lists every policy.
    _module: str | None = None
    # The entry points that load the module at startup, with the extras each must not load.
    _startup: tuple[_Startup, ...] = ()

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
                policy.name: {
                    "dependencies": list(policy.dependencies),
                    "source": policy.source,
                    "reason": policy.reason,
                    "only": list(policy.only),
                    "indirect": policy.indirect,
                }
                for policy in self._importers
            },
        }

    def lines(self) -> list[str]:
        """The policies that concern the module, and a count of the others."""
        extras = [extra for extra in self._extras if self._is_entry(extra)]
        importers = [policy for policy in self._importers if self._may_import(policy)]
        lines = [
            f"Keep {', '.join(extra.entries)} loadable without extra {extra.extra} ({', '.join(extra.imports)})"
            for extra in extras
        ]
        lines.extend(self._startup_lines())
        for item in self._symbols:
            names = ", ".join(item.allowed) or "(none)"
            lines.append(
                f"{item.consumer} may import from {item.entry} ({item.source}, {item.key}): {names}"
            )
        for policy in importers:
            allowed = ", ".join(policy.only) or "(none)"
            lines.append(
                f"Direct importers of {', '.join(policy.dependencies)} ({policy.origin}): {allowed}"
            )
            if policy.reason:
                lines.append(f"  {policy.reason}")
        # Elsewhere, an owner that may be reached indirectly changes what the layer needs.
        reached = [
            policy
            for policy in self._importers
            if policy.indirect == "allow" and policy not in importers
        ]
        lines.extend(
            f"Reach {', '.join(policy.dependencies)} only through {', '.join(policy.only)} ({policy.origin}); this layer needs no third_party grant for that"
            for policy in reached
        )
        concerned = [extra for extra in self._extras if self._concerns(extra)]
        others = [
            _plural(
                len(self._importers) - len(importers) - len(reached),
                "dependency owner",
            ),
            _plural(len(self._extras) - len(concerned), "optional extra"),
        ]
        unrelated = [count for count in others if not count.startswith("0 ")]
        if unrelated:
            lines.append(
                f"{' and '.join(unrelated)} declared elsewhere (--format json lists them)"
            )
        return lines

    def _concerns(self, extra: _OptionalExtra) -> bool:
        """Whether the module is an entry of ``extra`` or loaded by one at startup."""
        return self._is_entry(extra) or any(
            item.extra == extra.extra for item in self._startup
        )

    def _is_entry(self, extra: _OptionalExtra) -> bool:
        return self._module is None or self._module in extra.entries

    def _may_import(self, policy: _Importers) -> bool:
        return self._module is None or any(
            module_matches(pattern, self._module) for pattern in policy.only
        )

    def _startup_lines(self) -> list[str]:
        """The entry points that load the module, then every extra one of them protects."""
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
    source: Callable[[str], str],
    startup_loads: Sequence[Mapping[str, Any]] = (),
) -> ImportPolicies:
    """The dependency policies of ``root``, as they concern ``module``.

    ``startup_loads`` holds the first-party modules each optional-import entry
    loads at startup, as the core reports them.
    """
    return ImportPolicies(
        tuple(
            _OptionalExtra(
                extra, tuple(root.optional_entries(extra)), tuple(policy.imports)
            )
            for extra, policy in root.optional_imports.items()
        ),
        _symbol_access(ctx, module, source),
        tuple(
            _Importers(
                name,
                tuple(policy.dependencies or (name,)),
                tuple(policy.only),
                policy.reason,
                indirect=policy.indirect,
                source=source(f"architecture.importers.{name}.only"),
            )
            for name, policy in root.importers.items()
        ),
        module,
        tuple(
            _Startup(load["entry"], load["extra"], tuple(load["imports"]))
            for load in startup_loads
            if _loads_at_startup(load, module)
        ),
    )


@dataclass(frozen=True, slots=True)
class _Importers:
    name: str
    dependencies: tuple[str, ...]
    only: tuple[str, ...]
    reason: str | None
    indirect: str
    source: str

    @property
    def origin(self) -> str:
        """The declaring file, with the policy name when it groups dependencies."""
        if self.dependencies == (self.name,):
            return self.source
        return f"importers.{self.name}, {self.source}"


@dataclass(frozen=True, slots=True)
class _SymbolAccess:
    entry: str
    consumer: str
    allowed: tuple[str, ...]
    key: str
    source: str


@dataclass(frozen=True, slots=True)
class _Startup:
    entry: str
    extra: str
    imports: tuple[str, ...]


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


def _loads_at_startup(load: Mapping[str, Any], module: str | None) -> bool:
    """Whether the entry of ``load`` loads ``module``, another module, at startup."""
    return module is not None and module != load["entry"] and module in load["modules"]


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"
