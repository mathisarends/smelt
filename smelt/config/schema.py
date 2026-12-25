from __future__ import annotations

import re
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from .extended_lists import EXTENDABLE_LISTS
from .models import TEST_PARAMETERS, PackagePolicy, SmeltConfig

if TYPE_CHECKING:
    from .documents import JsonObject

SCHEMA_ID = (
    "https://raw.githubusercontent.com/mathisarends/smelt/main/smelt.schema.json"
)
_RELEASE = re.compile(r"\d+\.\d+\.\d+")
_MODELINE = re.compile(
    r"^(# yaml-language-server: \$schema=)"
    r"https://raw\.githubusercontent\.com/mathisarends/smelt/v(\d+\.\d+\.\d+)/smelt\.schema\.json",
    re.MULTILINE,
)

_REASON = {"type": "string", "minLength": 1, "pattern": r"\S"}
_LIST_SECTIONS = {
    "architecture.import_graph": "ImportsConfig",
    "docs": "DocsConfig",
    "style": "StyleConfig",
    "tests": "TestsConfig",
}


def schema_url(version: str) -> str:
    if _RELEASE.fullmatch(version) is None:
        return SCHEMA_ID
    return f"https://raw.githubusercontent.com/mathisarends/smelt/v{version}/smelt.schema.json"


def schema_version(text: str) -> str | None:
    match = _MODELINE.search(text)
    return match[2] if match else None


def update_schema_url(text: str, version: str) -> str:
    return _MODELINE.sub(lambda match: match[1] + schema_url(version), text)


def config_json_schema() -> JsonObject:
    schema = SmeltConfig.model_json_schema()
    schema.pop("required", None)
    for definition in schema.get("$defs", {}).values():
        definition.pop("required", None)
    schema["$defs"]["RuleOverride"]["anyOf"] = [
        *(
            {"required": [name]}
            for name in (
                "max",
                "min_keys",
                *(parameter for _, parameter in TEST_PARAMETERS.values()),
            )
        ),
        {"required": ["severity", "reason"]},
    ]
    for field in TEST_PARAMETERS:
        del schema["$defs"]["TestsConfig"]["properties"][field]
    schema["$defs"]["ImportStyleConfig"] = {
        "anyOf": [
            {"enum": ["absolute", "relative"]},
            schema["$defs"]["ImportStyleConfig"],
        ]
    }
    _describe_style_values(schema["$defs"])
    _describe_extensions(schema["$defs"])
    schema["properties"].pop("members", None)
    for name in ("MemberConfig", "MemberProjectConfig"):
        schema.get("$defs", {}).pop(name, None)
    schema["properties"]["style"] = {
        "anyOf": [
            schema["properties"]["style"],
            {"$ref": "#/$defs/MemberStyleConfig"},
        ],
    }
    base = {"type": "string", "minLength": 1}
    schema["properties"]["extends"] = {
        "anyOf": [
            base,
            {"type": "array", "items": base, "minItems": 1, "uniqueItems": True},
        ],
        "description": "The bases this file builds on, applied in order before it: local files relative to this file. Mappings merge; lists replace, and {extend: [...]} adds to a list of checks. All project paths remain relative to the selected workspace config.",
    }
    policy = schema.get("$defs", {}).get("ThirdPartyPolicy")
    if policy is not None:
        schema["$defs"]["ThirdPartyPolicy"] = {
            "anyOf": [{"enum": ["allow", "deny"], "type": "string"}, policy],
        }
    _describe_versions(schema)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        **schema,
        "title": "smelt.yml",
    }


def _describe_versions(schema: dict[str, Any]) -> None:
    definitions = schema["$defs"]
    for model in (
        "ProjectConfig",
        "ArchitectureConfig",
        "LayerConfig",
        "CrossFeatureConfig",
        "OptionalImports",
    ):
        definitions[model + "V4"] = deepcopy(definitions[model])
    exclude = definitions["ProjectConfigV4"]["properties"]["exclude"]
    exclude.update(
        type=["array", "object"],
        additionalProperties={"type": "string", "minLength": 1},
    )
    _describe_architecture(definitions)
    properties = schema["properties"]
    current = {
        "project": {"$ref": "#/$defs/ProjectConfigV4"},
        "architecture": {"$ref": "#/$defs/ArchitectureConfigV4"},
        "overrides": _targets_schema(definitions, "StyleOverride"),
    }
    previous = {key: properties[key] for key in current}
    for key, option in current.items():
        properties[key] = {"anyOf": [previous[key], option]}
    schema["allOf"] = [
        {
            "if": {
                "required": ["version"],
                "properties": {"version": {"const": version}},
            },
            "then": {"properties": fields},
        }
        for version, fields in ((3, previous), (4, current))
    ]


def _describe_architecture(definitions: dict[str, Any]) -> None:
    arch = definitions["ArchitectureConfigV4"]["properties"]
    arch["layer_root"] = {
        "type": "string",
        "description": "Place layers without a path or modules under this package by layer name.",
    }
    arch["default_third_party"] = {
        "enum": ["allow", "deny"],
        "default": "allow",
        "description": "Default for external imports in each layer. Members inherit the workspace value unless they set their own. A layer's third_party.default takes precedence.",
    }
    arch["layers"]["additionalProperties"] = {"$ref": "#/$defs/LayerConfigV4"}
    layer = definitions["LayerConfigV4"]["properties"]
    del layer["path"]
    layer["feature_path"] = {
        "type": "string",
        "description": "Dotted path within each feature.",
    }
    layer["root_path"] = {
        "type": "string",
        "description": "Dotted path within each root package when there are no features.",
    }
    definitions["LayerConfigV4"]["not"] = {"required": ["feature_path", "root_path"]}
    arch["cross_feature"] = {"$ref": "#/$defs/CrossFeatureConfigV4"}
    allow = definitions["CrossFeatureConfigV4"]["properties"]["allow"]
    allow.update(
        type=["array", "object"],
        additionalProperties={
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"},
        },
    )
    arch["packages"] = _targets_schema(definitions, "PackageBoundary")
    extra = definitions["OptionalImportsV4"]
    extra["not"] = {"required": ["entries", "add_entries"]}
    extra["properties"]["entries"]["description"] = (
        "Replace the shared entry modules for this extra."
    )
    extra["properties"]["add_entries"] = {
        "type": "array",
        "items": {"type": "string"},
        "description": "Check these modules in addition to default_entries.",
    }
    defaults = arch.pop("optional_import_entries")
    defaults["description"] = (
        "Modules checked for each extra unless entries replaces them."
    )
    arch["optional_imports"] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "default_entries": defaults,
            "extras": {
                "type": "object",
                "additionalProperties": {"$ref": "#/$defs/OptionalImportsV4"},
            },
        },
    }


def _targets_schema(definitions: dict[str, Any], name: str) -> JsonObject:
    model = definitions[name]
    fields = model["properties"]
    definitions[name + "V4"] = {
        **model,
        "required": ["match"],
        "properties": {
            **fields,
            "match": {
                "anyOf": [
                    fields["match"],
                    {"type": "array", "items": fields["match"], "minItems": 1},
                ]
            },
        },
    }
    return {
        "type": ["array", "object"],
        "items": {"$ref": f"#/$defs/{name}V4"},
        "additionalProperties": {"$ref": f"#/$defs/{name}"},
    }


def _describe_extensions(definitions: dict[str, Any]) -> None:
    for key in EXTENDABLE_LISTS:
        section, _, name = key.rpartition(".")
        option = definitions[_LIST_SECTIONS[section]]["properties"][name]
        reasoned = name in PackagePolicy.model_fields
        items = option["anyOf"][0]["anyOf"][0]["items"] if reasoned else option["items"]
        extension: dict[str, Any] = {
            "additionalProperties": False,
            "required": ["extend"],
            "properties": {
                "extend": {
                    "type": "array",
                    "items": items,
                    "minItems": 1,
                    "description": "Entries to add to the list of a base.",
                }
            },
        }
        if reasoned:
            extension["properties"]["reason"] = _REASON
            option["anyOf"].append({"type": "object", **extension})
        else:
            option.update(type=["array", "object"], **extension)


def _describe_style_values(definitions: dict[str, Any]) -> None:
    for model in ("StyleConfig", "MemberStyleConfig"):
        properties = definitions[model]["properties"]
        properties["reasons"]["deprecated"] = True
        for name in PackagePolicy.model_fields:
            option = properties[name]
            properties[name] = {
                "description": option.get("description", ""),
                "anyOf": [
                    option,
                    {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["value", "reason"],
                        "properties": {
                            "value": {"allOf": [option, {"not": {"type": "null"}}]},
                            "reason": _REASON,
                        },
                    },
                ],
            }
