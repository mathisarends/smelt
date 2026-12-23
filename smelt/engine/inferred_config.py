from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from smelt.analysis.workspace import WorkspaceMember

    from .mirror_inference import MirrorGuess


@dataclass(frozen=True, slots=True)
class InferredLayer:
    name: str
    path: str
    may_depend_on: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CompositionCandidate:
    module: str
    chain: tuple[str, ...]
    confidence: str
    reason: str


class InferredConfig:
    def __init__(
        self,
        root_packages: list[str],
        source_roots: list[str],
        test_roots: list[str],
        *,
        members: Sequence[WorkspaceMember] = (),
    ) -> None:
        self.root_packages = root_packages
        self.source_roots = source_roots
        self.test_roots = test_roots
        self.members = tuple(members)
        self.features_root: str | None = None
        self.features_pattern: str | None = None
        self.features: list[str] = []
        self.shared: list[str] = []
        self.composition_root: list[str] = []
        self.wiring: list[str] = []
        self.modules: dict[str, str] = {}
        self.unclassified_roots: list[str] = []
        self.mirror: MirrorGuess | None = None
        self.layers: list[InferredLayer] = []
        self.layer_gaps: tuple[str, ...] = ()
        self.evidence: dict[str, str] = {}
        self.candidates: list[CompositionCandidate] = []

    @property
    def has_features(self) -> bool:
        return self.features_root is not None or self.features_pattern is not None
