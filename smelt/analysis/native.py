from __future__ import annotations

from typing import TYPE_CHECKING, Any

from smelt.config import native

from .errors import AnalysisError

if TYPE_CHECKING:
    from smelt.config.documents import JsonObject


def request(flag: str, payload: dict[str, Any]) -> JsonObject:
    try:
        return native.request(flag, payload)
    except native.NativeError as exc:
        raise AnalysisError(str(exc)) from exc
