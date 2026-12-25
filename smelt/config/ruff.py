import math
from collections.abc import Mapping

import tomli_w

type RuffOption = str | int | float | bool | list[RuffOption] | dict[str, RuffOption]


def render_ruff(settings: Mapping[str, RuffOption]) -> str:
    return tomli_w.dumps(settings)


def validate_ruff(settings: object) -> Mapping[str, RuffOption]:
    if not isinstance(settings, dict):
        raise ValueError("expected a mapping of Ruff settings")
    if not _supported(settings):
        raise ValueError(
            "Ruff settings require string keys and TOML values. "
            "Use strings, booleans, finite numbers, lists or mappings."
        )
    return settings


def _supported(value: object) -> bool:
    match value:
        case str() | bool():
            return True
        case int():
            return -(2**63) <= value < 2**63
        case float():
            return math.isfinite(value)
        case list():
            return all(_supported(item) for item in value)
        case dict():
            return all(isinstance(k, str) and _supported(v) for k, v in value.items())
        case _:
            return False
