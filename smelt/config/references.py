"""Match statically resolved name and attribute loads in project-defined rules."""

from dataclasses import dataclass, field

from smelt.config.matchers import SourceMatcher


@dataclass(frozen=True, slots=True)
class ReferenceMatcher(SourceMatcher):
    kind: str = field(default="reference", init=False)


def to(  # smelt: ignore[visibility/test-only-public-function] -- Public API that project rule modules call as references.to(...).
    target: str,
) -> ReferenceMatcher:
    return ReferenceMatcher(target)
