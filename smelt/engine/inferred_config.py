"""The starter policy that init infers from a project's layout."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from smelt.analysis.workspace import WorkspaceMember
    from smelt.engine.mirror_inference import MirrorGuess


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
