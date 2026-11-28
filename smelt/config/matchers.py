"""Validation and file selection shared by project rule matchers."""

from dataclasses import dataclass, field, replace
from typing import Self


@dataclass(frozen=True, slots=True)
class SourceMatcher:
    target: str
    layer: str | None = None
    excluded_modules: tuple[str, ...] = field(default=(), kw_only=True)
    kind: str = field(init=False)

    def __post_init__(self) -> None:
        _require_target(self.target, self.kind)
        _require_layer(self.layer)
        _require_exclusions(self.excluded_modules)

    def in_layer(self, layer: str) -> Self:
        return replace(self, layer=layer)

    def outside(self, *modules: str) -> Self:
        if not modules:
            raise ValueError("outside requires at least one qualified module name")
        return replace(self, excluded_modules=(*self.excluded_modules, *modules))


def _require_target(target: str, kind: str) -> None:
    if not _is_module(target) or "." not in target:
        raise ValueError(
            f"expected a qualified {kind} target such as 'package.member', got {target!r}"
        )


def _require_layer(layer: str | None) -> None:
    if layer is not None and not (isinstance(layer, str) and layer.strip()):
        raise ValueError(f"expected a layer name, got {layer!r}")


def _require_exclusions(modules: tuple[str, ...]) -> None:
    for module in modules:
        if not _is_module(module):
            raise ValueError(f"expected a qualified module name, got {module!r}")


def _is_module(value: object) -> bool:
    return isinstance(value, str) and all(
        part.isidentifier() for part in value.split(".")
    )
