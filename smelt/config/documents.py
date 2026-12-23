from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import date, time

    from pydantic import JsonValue

type JsonObject = dict[str, JsonValue]
type _TomlValue = (
    str | int | float | date | time | list[_TomlValue] | dict[str, _TomlValue]
)
type TomlTable = dict[str, _TomlValue]
