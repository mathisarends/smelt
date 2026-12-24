from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Self

from smelt.model import ModuleKind

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.model import ModuleInfo

type CoverageStatus = Literal[
    "governed", "facade", "unclassified", "uncovered", "excluded", "test_support"
]


@dataclass(frozen=True, slots=True)
class CoverageEntry:
    path: str
    module: str | None
    status: CoverageStatus
    kind: str | None = None
    feature: str | None = None
    layer: str | None = None
    wiring: bool = False
    central: bool = False
    reason: str | None = None
    policies: tuple[str, ...] = ()
    source_root: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "module": self.module,
            "status": self.status,
            "kind": self.kind,
            "feature": self.feature,
            "layer": self.layer,
            "wiring": self.wiring,
            "central": self.central,
            "reason": self.reason,
            "policies": list(self.policies),
            "source_root": self.source_root,
        }


@dataclass(frozen=True, slots=True)
class CoverageIndex:
    entries: tuple[CoverageEntry, ...]
    scan_roots: tuple[str, ...]
    unexplained_exclusions: tuple[str, ...]
    discovery_errors: tuple[str, ...] = ()

    @classmethod
    def from_report(cls, coverage: Mapping[str, Any]) -> Self:
        return cls(
            tuple(
                CoverageEntry(
                    entry["path"],
                    entry["module"],
                    entry["status"],
                    kind=entry["kind"],
                    feature=entry["feature"],
                    layer=entry["layer"],
                    wiring=entry["wiring"],
                    central=entry["central"],
                    reason=entry["reason"],
                    policies=tuple(entry["policies"]),
                    source_root=entry["source_root"],
                )
                for entry in coverage["inventory"]
            ),
            tuple(coverage["scan_roots"]),
            tuple(coverage["unexplained_exclusions"]),
            tuple(coverage["discovery_errors"]),
        )

    @property
    def gaps(self) -> tuple[CoverageEntry, ...]:
        return tuple(
            entry
            for entry in self.entries
            if entry.status in ("unclassified", "uncovered")
        )

    @property
    def complete(self) -> bool:
        return (
            not self.gaps
            and not self.unexplained_exclusions
            and not self.discovery_errors
        )

    def for_path(self, path: str) -> CoverageEntry | None:
        return next((entry for entry in self.entries if entry.path == path), None)


def is_governed(info: ModuleInfo | None, *, layers_declared: bool = True) -> bool:
    if info is None:
        return False
    governed_by_feature = info.feature is not None and not layers_declared
    if info.layer or governed_by_feature:
        return True
    return bool(
        info.wiring or info.kind in (ModuleKind.SHARED, ModuleKind.COMPOSITION_ROOT)
    )
