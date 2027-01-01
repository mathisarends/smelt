from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from .errors import ConfigError, invalid
from .models import PackagePolicy

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from .documents import JsonObject


@dataclass(frozen=True, slots=True)
class RuleOptions:
    fields: Mapping[str, str]
    group: str | None
    defaults: Mapping[str, JsonValue]


RULE_OPTIONS = {
    name: RuleOptions(
        fields=MappingProxyType(options.get("fields", {})),
        group=options.get("group"),
        defaults=MappingProxyType(options.get("defaults", {})),
    )
    for name, options in json.loads(
        Path(__file__).with_suffix(".json").read_text(encoding="utf-8")
    ).items()
}
_CONTROLS = frozenset({"state", "reason"})


def compile_rules(
    raw: JsonObject, *, source: str | None, inherited: JsonObject | None = None
) -> JsonObject:
    base = _style_of(inherited)
    try:
        compiled = _scope(raw, "", outer=(base,))
        outer = (_style_of(compiled), base)
        rows = raw.get("overrides")
        match rows:
            case list():
                compiled["overrides"] = [
                    _override(row, f"overrides[{index}].", outer=outer)
                    for index, row in enumerate(rows)
                ]
            case dict():
                known = inherited.get("overrides") if inherited else None
                known = known if isinstance(known, dict) else {}
                compiled["overrides"] = {
                    name: _override(
                        row,
                        f"overrides.{name}.",
                        outer=(_style_of(known.get(name)), *outer),
                    )
                    for name, row in rows.items()
                }
        return compiled
    except ConfigError as exc:
        raise ConfigError(exc.issues, source) from exc


def _style_of(scope: JsonValue) -> JsonObject:
    style = scope.get("style") if isinstance(scope, dict) else None
    return style if isinstance(style, dict) else {}


def _override(
    row: JsonValue, prefix: str, *, outer: tuple[JsonObject, ...]
) -> JsonValue:
    return _scope(row, prefix, outer=outer) if isinstance(row, dict) else row


def _scope(
    raw: JsonObject, prefix: str, *, outer: tuple[JsonObject, ...]
) -> JsonObject:
    if "style" in raw:
        invalid(
            prefix + "style",
            "version 6 puts options under rules; run `smelt config migrate --write`",
        )
    entries = raw.get("rules")
    if not isinstance(entries, dict):
        return raw.copy()
    style: JsonObject = {}
    rules: JsonObject = {}
    for name, entry in entries.items():
        path = f"{prefix}rules.{name}"
        if not isinstance(entry, dict) and entry != "on":
            rules[name] = entry
            continue
        options = entry.copy() if isinstance(entry, dict) else {}
        spec = RULE_OPTIONS.get(name)
        if spec is not None:
            _extract(spec, options, style=style, path=path, outer=outer)
        if isinstance(entry, dict) and entry.keys() - _CONTROLS:
            options.setdefault("state", "on")
            if options.keys() == {"state"}:
                rules[name] = options["state"]
                continue
        rules[name] = options if isinstance(entry, dict) else entry
    compiled = raw | {"rules": rules}
    if style:
        compiled["style"] = style
    return compiled


def _extract(
    spec: RuleOptions,
    options: JsonObject,
    *,
    style: JsonObject,
    path: str,
    outer: tuple[JsonObject, ...],
) -> None:
    values: JsonObject = {}
    if spec.group:
        group = {k: options.pop(k) for k in tuple(options) if k not in _CONTROLS}
        if group:
            values[spec.group] = group
    for field_name, key in spec.fields.items():
        if field_name not in options:
            continue
        value = options.pop(field_name)
        if key == "docstrings":
            if value not in ([], ["interfaces"]):
                invalid(f"{path}.except", "expected [] or [interfaces]")
            value = "interfaces" if value else "forbid"
        values[key] = value
    if options.get("state") != "off" and (not values or "docstrings" in spec.defaults):
        for key, default in spec.defaults.items():
            unset = _unset(key, default, outer)
            if key not in values and unset is not None:
                values[key] = unset
    _record(style, values, spec=spec, options=options)


def _unset(
    key: str, default: JsonValue, outer: tuple[JsonObject, ...]
) -> JsonValue | None:
    for style in outer:
        if key not in style:
            continue
        known = style[key]
        if not isinstance(default, dict) or not isinstance(known, dict):
            return None
        default = {name: value for name, value in default.items() if name not in known}
        if not default:
            return None
    return default


def _record(
    style: JsonObject, values: JsonObject, *, spec: RuleOptions, options: JsonObject
) -> None:
    for key, value in values.items():
        if key == "future_annotations" and key in style and "mode" not in spec.fields:
            continue
        style[key] = value
        if key in PackagePolicy.model_fields and "reason" in options:
            reasons = style.setdefault("reasons", {})
            if isinstance(reasons, dict):
                reasons[key] = options["reason"]


def _option_targets() -> dict[str, tuple[str, str]]:
    targets = {"comments": ("layout/forbidden-comment", "")}
    for name, spec in RULE_OPTIONS.items():
        for field_name, key in spec.fields.items():
            targets[key] = (name, field_name)
        if spec.group is not None:
            targets[spec.group] = (name, "")
    return targets


_TARGETS = _option_targets()


def rule_path(path: str) -> str:
    prefix, marker, option = path.rpartition("style.")
    if not marker:
        return path
    reason = option.startswith("reasons.")
    option = option.removeprefix("reasons.")
    key = option.partition(".")[0].partition("[")[0]
    if key not in _TARGETS:
        return path
    name, parameter = _TARGETS[key]
    if reason:
        parameter = "reason"
    root = f"{prefix}rules.{name}"
    return root + (f".{parameter}" if parameter else "") + option[len(key) :]


def rule_error(error: ConfigError) -> ConfigError:
    issues = [replace(issue, path=rule_path(issue.path)) for issue in error.issues]
    return ConfigError(issues, error.source)


def export_rules(scope: JsonObject) -> None:
    style = scope.pop("style", {})
    rules = scope.get("rules", {})
    if not isinstance(style, dict) or not isinstance(rules, dict):
        return
    parameters = style_parameters(style)
    for name in dict.fromkeys((*rules, *parameters)):
        rules[name] = rule_entry(rules.get(name), parameters.get(name, {}))
    if rules:
        scope["rules"] = rules
    overrides = scope.get("overrides")
    if isinstance(overrides, dict):
        for row in overrides.values():
            if isinstance(row, dict):
                export_rules(row)


def style_parameters(style: JsonObject) -> dict[str, JsonObject]:
    entries: dict[str, JsonObject] = {}
    reasons = style.get("reasons", {})
    if not isinstance(reasons, dict):
        invalid("style.reasons", "expected a mapping of reasons")
    for option in reasons:
        if option not in style or option not in PackagePolicy.model_fields:
            invalid(f"style.reasons.{option}", "expected an option set in this scope")
    for option, value in style.items():
        if option == "reasons":
            continue
        if option not in _TARGETS:
            invalid(f"style.{option}", "unknown convention")
        name, parameter = _TARGETS[option]
        entry = entries.setdefault(name, {})
        setting = _value(option, value, reasons.get(option), entry=entry)
        _put_value(option, setting, entry=entry, parameter=parameter)
    return entries


def rule_entry(current: JsonValue, values: JsonObject) -> JsonValue:
    options = _options(current)
    for key, value in values.items():
        if key == "reason":
            _add_reason(options, value)
        elif key == "state" and options.get("state") == "off":
            continue
        elif key != "state" and key in options and value != options[key]:
            invalid(f"rules.{key}", "conflicting values for this rule option")
        else:
            options[key] = value
    if options.keys() <= {"state"}:
        return options.get("state", "on")
    if options.keys() <= _CONTROLS:
        options.setdefault("state", "on")
    elif options.get("state") == "on":
        options.pop("state")
    return options


def _value(
    option: str, value: JsonValue, reason: JsonValue, *, entry: JsonObject
) -> JsonValue:
    if isinstance(value, dict) and "reason" in value:
        if reason is not None:
            invalid(f"style.{option}", "duplicate reason")
        _add_reason(entry, value["reason"])
        if "extend" in value:
            return {k: v for k, v in value.items() if k != "reason"}
        if value.keys() == {"value", "reason"}:
            return value["value"]
        invalid(f"style.{option}", "expected value and reason")
    if reason is not None:
        _add_reason(entry, reason)
    return value


def _add_reason(entry: JsonObject, reason: JsonValue) -> None:
    if not isinstance(reason, str) or not reason.strip():
        invalid("reason", "a reason must be a non-empty string")
    previous = entry.get("reason")
    if previous != reason:
        entry["reason"] = f"{previous} {reason}" if previous else reason


def _put_value(
    option: str, value: JsonValue, *, entry: JsonObject, parameter: str
) -> None:
    if option in ("comments", "docstrings"):
        _documentation(option, value, entry)
    elif (
        option in ("reexports", "module_docstrings", "future_annotations")
        and value == "allow"
    ):
        entry["state"] = "off"
    elif parameter:
        entry[parameter] = value
    elif option == "imports" and isinstance(value, str):
        entry["style"] = value
    elif isinstance(value, dict):
        if (option == "type_dispatch" and value.get("style") == "allow") or (
            not value and option in {"file_naming", "errors"}
        ):
            entry["state"] = "off"
        else:
            entry.update(value)
    else:
        invalid(f"style.{option}", "expected a mapping")


def _documentation(option: str, value: JsonValue, entry: JsonObject) -> None:
    if value == "allow":
        entry["state"] = "off"
    elif option == "docstrings" and value in ("interfaces", "forbid"):
        entry["except"] = ["interfaces"] if value == "interfaces" else []
    elif option == "comments" and value == "forbid":
        entry["state"] = "on"
    else:
        invalid(f"style.{option}", "unknown documentation convention")


def _options(current: JsonValue) -> JsonObject:
    if isinstance(current, dict):
        return current.copy()
    if current in ("on", "off"):
        return {"state": current}
    if current is None:
        return {}
    return invalid("rules", "expected on, off or a mapping of rule parameters")
