from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Self

_SUMMARY = frozenset(
    {
        "mode",
        "complete",
        "counts",
        "policy_hash",
        "architecture_configured",
        "discovery_errors",
        "omitted_workspace_members",
        "scope",
    }
)


@dataclass(frozen=True, slots=True)
class InventoryEntry:
    status: str
    path: str
    reason: str | None


@dataclass(frozen=True, slots=True)
class IgnoreUsage:
    key: str
    source: str
    rule: str
    scope: tuple[str, ...]
    reason: str | None
    ignored: int
    ignored_by_path: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class MissingMember:
    path: str
    reason: str


@dataclass(frozen=True, slots=True)
class UnjudgedIgnores:
    entries: tuple[str, ...]
    members: tuple[MissingMember, ...]


class CoverageReport:
    def __init__(self, document: Mapping[str, Any]) -> None:
        self._document = document

    def without_inventory(self) -> Self:
        document = dict(self._document)
        document.pop("inventory", None)
        return type(self)(document)

    @property
    def strict(self) -> bool:
        return self.mode == "strict"

    @property
    def mode(self) -> str:
        return str(self._document.get("mode", "configured"))

    @property
    def workspace(self) -> bool:
        return self._document.get("scope") == "workspace"

    @property
    def architecture_configured(self) -> bool:
        return bool(self._document.get("architecture_configured", True))

    @property
    def complete(self) -> bool:
        return bool(self._document.get("complete"))

    @property
    def uncovered(self) -> int:
        return int(self._document.get("counts", {}).get("uncovered", 0))

    @property
    def unclassified(self) -> int:
        return int(self._document.get("counts", {}).get("unclassified", 0))

    @property
    def policy_hash(self) -> str | None:
        return self._document.get("policy_hash")

    @property
    def discovery_errors(self) -> tuple[str, ...]:
        return tuple(self._document.get("discovery_errors", ()))

    @property
    def inventory(self) -> tuple[InventoryEntry, ...]:
        return tuple(
            InventoryEntry(entry["status"], entry["path"], entry["reason"])
            for entry in self._document.get("inventory", ())
        )

    @property
    def ignores(self) -> tuple[IgnoreUsage, ...]:
        return tuple(
            IgnoreUsage(
                entry["key"],
                entry["source"],
                entry["rule"],
                (*entry["paths"], *entry["modules"]),
                entry["reason"],
                entry["ignored"],
                MappingProxyType(entry.get("ignored_by_path", {})),
            )
            for entry in self._document.get("ignores", ())
        )

    @property
    def unjudged_ignores(self) -> UnjudgedIgnores | None:
        unjudged = self._document.get("unjudged_ignores")
        if not unjudged:
            return None
        return UnjudgedIgnores(
            tuple(unjudged["entries"]),
            tuple(
                MissingMember(member["path"], member["reason"])
                for member in unjudged["members"]
            ),
        )

    def to_json(self, *, detailed: bool = True) -> dict[str, Any]:
        return {
            key: value
            for key, value in self._document.items()
            if detailed or key in _SUMMARY
        }
