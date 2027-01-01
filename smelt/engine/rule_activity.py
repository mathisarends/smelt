from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

from smelt.config.rule_options import RULE_OPTIONS
from smelt.rules.activation import POLICIES

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from smelt.config.documents import JsonObject

_ANONYMOUS_DICT = "modeling/anonymous-dict-return"
_REEXPORTS = "api/reexport-convention"


class RuleActivity:
    def __init__(
        self,
        switches: Mapping[str, str] = MappingProxyType({}),
        style: Mapping[str, JsonValue] = MappingProxyType({}),
    ) -> None:
        self._switches = dict(switches)
        self.style = dict(style)

    def copy(self) -> RuleActivity:
        return RuleActivity(self._switches, self.style)

    def declare(self, scope: JsonObject, *, local: bool) -> None:
        rules, style = _mapping(scope, "rules"), _mapping(scope, "style")
        if local:
            active = [name for name in RULE_OPTIONS if self.runs(name)]
            self._switches |= dict.fromkeys(active, "on")
        self._declare_switches(rules, local=local)
        for option, value in style.items():
            if option != "reasons":
                self.style[option] = self._merged(option, value, local=local)

    def waits_for_policy(self, name: str) -> bool:
        options = RULE_OPTIONS.get(name)
        if options is None or options.defaults or self.runs(name):
            return False
        activation = POLICIES.get(name)
        required = activation is not None and activation.required
        return required and self.switch(name) == "on"

    def runs(self, name: str) -> bool:
        switch = self.switch(name)
        activation = POLICIES.get(name)
        if switch == "off" or (
            name == _REEXPORTS and self.style.get("reexports") == "allow"
        ):
            return False
        if name not in RULE_OPTIONS or activation is None:
            return switch == "on"
        return _declares(name, self.style) or (
            switch == "on" and not activation.required
        )

    def switch(self, name: str) -> str | None:
        family = name.partition("/")[0]
        known = self._switches
        return known.get(name, known.get(family, known.get("ALL")))

    def _declare_switches(self, rules: Mapping[str, JsonValue], *, local: bool) -> None:
        previous = self.copy()
        for key in rules:
            selector = str(key).removesuffix("/")
            if "/" in selector:
                continue
            for known in tuple(self._switches):
                if selector in ("ALL", known.partition("/")[0]):
                    del self._switches[known]
            self._switches[selector] = "off"
        for name, value in rules.items():
            if "/" not in str(name).removesuffix("/"):
                continue
            state = value.get("state") if isinstance(value, dict) else value
            if state in ("on", "off"):
                self._switches[name] = str(state)
            elif previous.switch(name) is None and (not local or _implies(name, value)):
                self._switches[name] = "on"

    def _merged(self, option: str, value: JsonValue, *, local: bool) -> JsonValue:
        if not isinstance(value, dict):
            return value
        if "value" in value:
            return value["value"]
        known = self.style.get(option)
        return known | value if isinstance(known, dict) and not local else value


def merged_scopes(known: JsonObject, scope: JsonObject) -> JsonObject:
    merged = known.copy()
    for key, value in scope.items():
        if isinstance(value, dict):
            merged[key] = merged_scopes(_mapping(known, key), value)
        else:
            merged[key] = value
    return merged


def _implies(name: str, value: JsonValue) -> bool:
    return name == _ANONYMOUS_DICT and isinstance(value, dict) and "min_keys" in value


def _mapping(scope: JsonObject, key: str) -> JsonObject:
    value = scope.get(key)
    return value if isinstance(value, dict) else {}


def _declares(name: str, style: JsonObject) -> bool:
    match name:
        case "idioms/prefer-match-type-dispatch":
            dispatch = style.get("type_dispatch")
            return isinstance(dispatch, dict) and dispatch.get("style") != "allow"
        case "modeling/prefer-domain-exception":
            errors = style.get("errors")
            return isinstance(errors, dict) and bool(errors.get("base"))
        case "layout/file-name-convention":
            naming = style.get("file_naming")
            return isinstance(naming, dict) and any(naming.values())
        case "layout/module-name-convention":
            return (
                bool(style.get("forbidden_names"))
                or style.get("private_modules") == "forbid"
            )
    activation = POLICIES[name]
    value = style.get(activation.option) if activation.option else None
    return value is not None and activation.accept(value)
