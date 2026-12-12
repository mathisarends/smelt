"""Match statically resolved calls in project-defined rules."""

from __future__ import annotations

from dataclasses import dataclass, field

from smelt.config.matchers import SourceMatcher


@dataclass(frozen=True, slots=True)
class CallMatcher(SourceMatcher):
    kind: str = field(default="call", init=False)


def to(  # smelt: ignore[visibility/test-only-public-function] -- Public API that project rule modules call as calls.to(...).
    target: str,
) -> CallMatcher:
    return CallMatcher(target)
