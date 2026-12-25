from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from smelt.config import SmeltConfig
    from smelt.rules.base import RuleContract, RuleSet


@dataclass(frozen=True, slots=True)
class DormantRule:
    rule: str
    severity: str
    file: str
    policy: str

    @property
    def waits_for(self) -> str:
        condition = self.policy.removesuffix(".")
        return f"{condition[0].lower()}{condition[1:]}"

    def summary(self) -> str:
        return (
            f"{self.rule} ({self.severity} in {self.file}) is dormant until "
            f"{self.waits_for}"
        )

    def to_json(self) -> dict[str, str]:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "file": self.file,
            "waits_for": self.waits_for,
        }


def missing_policies(
    rules: RuleSet, policies: Iterable[SmeltConfig]
) -> Iterator[tuple[RuleContract, str]]:
    declared = tuple(policies)
    for rule in rules.rules:
        activation = getattr(rule, "activation", None)
        if (
            activation is not None
            and activation.required
            and not any(activation.matches(policy) for policy in declared)
        ):
            yield rule, activation.description
