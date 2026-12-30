from __future__ import annotations

from typing import TYPE_CHECKING

from .architecture import EVERYWHERE, is_module_pattern
from .errors import invalid
from .patterns import is_dotted

if TYPE_CHECKING:
    from collections.abc import Collection

    from pydantic import JsonValue

    from .documents import JsonObject

MIGRATE = "Run smelt config migrate --write"


def check_third_party(arch: JsonObject, prefix: str) -> None:
    path = prefix + "third_party"
    policy = arch["third_party"]
    layers = arch.get("layers")
    names = layers.keys() if isinstance(layers, dict) else ()
    if not isinstance(policy, dict):
        invalid(path, "expected a mapping of layers or modules to library lists")
    everywhere = policy.get(EVERYWHERE)
    for key, libraries in policy.items():
        location = f"{path}.{key}"
        _check_libraries(libraries, location, layer=key in names)
        if key == EVERYWHERE or key in names:
            continue
        _check_module_key(str(key), location, layers=names)
        for library in libraries if isinstance(libraries, list) else ():
            if isinstance(everywhere, list) and library in everywhere:
                invalid(
                    location,
                    f"{library} is already allowed {EVERYWHERE}; keep one entry",
                )


def _check_libraries(value: JsonValue, path: str, *, layer: bool) -> None:
    if value == "any" and layer:
        return
    if value in ("allow", "deny") or isinstance(value, dict):
        invalid(path, f"expected a list of libraries. {MIGRATE}")
    if not isinstance(value, list) or not all(is_dotted(item) for item in value):
        expected = "expected a list of dotted library names"
        invalid(path, f"{expected} or any" if layer else expected)


def _check_module_key(key: str, path: str, *, layers: Collection[str]) -> None:
    if key.endswith(".**"):
        invalid(path, "drop .**; a module entry also covers the modules below it")
    if not is_module_pattern(key):
        known = ", ".join([EVERYWHERE, *layers])
        invalid(path, f"expected {known} or a dotted module")
