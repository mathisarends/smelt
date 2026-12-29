from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .architecture_file import REFERENCE_PATTERN
from .extended_lists import EXTENDABLE_LISTS
from .models import TEST_PARAMETERS, PackagePolicy, SmeltConfig

if TYPE_CHECKING:
    from .documents import JsonObject

_REPOSITORY = "https://raw.githubusercontent.com/mathisarends/smelt"
_SCHEMA_PATH = "docs/schema/smelt.schema.json"
SCHEMA_ID = f"{_REPOSITORY}/main/{_SCHEMA_PATH}"
_LAST_ROOT_SCHEMA = (0, 35, 0)
_RELEASE = re.compile(r"\d+\.\d+\.\d+")
_MODELINE = re.compile(
    r"^(# yaml-language-server: \$schema=)"
    rf"{re.escape(_REPOSITORY)}/(?:v(\d+\.\d+\.\d+)|(main))/"
    r"(?:docs/schema/)?smelt\.schema\.json(?=\s|$)",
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
    release = tuple(map(int, version.split(".")))
    path = "smelt.schema.json" if release <= _LAST_ROOT_SCHEMA else _SCHEMA_PATH
    return f"{_REPOSITORY}/v{version}/{path}"


def schema_version(text: str) -> str | None:
    match = _MODELINE.search(text)
    if match is None:
        return None
    return match[2] if match[2] is not None else "main"


def update_schema_url(text: str, version: str) -> str:
    def replace(match: re.Match[str]) -> str:
        target = SCHEMA_ID if match[3] else schema_url(version)
        return match[1] + target

    return _MODELINE.sub(replace, text)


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
        {"required": ["state", "reason"]},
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
    _describe_policy(schema)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        **schema,
        "title": "smelt.yml",
    }


def _describe_policy(schema: dict[str, Any]) -> None:
    definitions = schema["$defs"]
    exclude = definitions["ProjectConfig"]["properties"]["exclude"]
    exclude.update(
        type=["array", "object"],
        additionalProperties={"type": "string", "minLength": 1},
    )
    _describe_architecture(definitions)
    reference = {
        "type": "string",
        "pattern": REFERENCE_PATTERN,
        "description": "Path to a local .smelt file relative to this policy, using forward slashes.",
    }
    definitions["ArchitectureConfig"]["properties"]["file"] = reference
    definitions["ArchitectureConfig"]["if"] = {"required": ["file"]}
    definitions["ArchitectureConfig"]["then"] = {
        "not": {
            "anyOf": [
                {"required": [name]}
                for name in (
                    "layers",
                    "layer_root",
                    "feature_paths",
                    "root_paths",
                    "third_party",
                    "cross_feature",
                )
            ]
        }
    }
    schema["properties"]["architecture"] = {
        "anyOf": [
            schema["properties"]["architecture"],
            reference,
        ]
    }
    schema["properties"]["overrides"] = _targets_schema(definitions, "StyleOverride")


def _describe_architecture(definitions: dict[str, Any]) -> None:
    arch = definitions["ArchitectureConfig"]["properties"]
    arch["layer_root"] = {
        "type": "string",
        "description": "Place layers without a path or modules under this package by layer name.",
    }
    arch["default_third_party"] = {
        "enum": ["allow", "deny"],
        "default": "allow",
        "description": "Default for external imports in each layer. Members inherit the workspace value unless they set their own. An explicit third_party.<layer>.default takes precedence.",
    }
    fields = definitions.pop("LayerConfig")["properties"]
    arch["layers"]["additionalProperties"] = fields["may_depend_on"]
    arch["layers"]["description"] = (
        "Each layer and the exact list of other layers it may import."
    )
    for name, field in (("third_party", "third_party"), ("layer_modules", "modules")):
        arch[name] = {"type": "object", "additionalProperties": fields[field]}
    definitions["FeaturesConfig"]["properties"]["layer_paths"] = {
        "enum": ["by_name"],
        "description": "Use each layer name as its path inside every feature unless feature_paths overrides it.",
    }
    for name, description in (
        (
            "feature_paths",
            "Dotted path per layer inside each feature, or '.' for its package initializer.",
        ),
        (
            "root_paths",
            "Dotted path per layer inside every root package without features.",
        ),
    ):
        arch[name] = {
            "type": "object",
            "description": description,
            "additionalProperties": {"type": "string", "minLength": 1},
        }
    allow = definitions["CrossFeatureConfig"]["properties"]["allow"]
    allow.update(
        type=["array", "object"],
        additionalProperties={
            "type": "array",
            "minItems": 1,
            "items": {"type": "string"},
        },
    )
    arch["packages"] = _targets_schema(definitions, "PackageBoundary")
    extra = definitions["OptionalImports"]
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
                "additionalProperties": {"$ref": "#/$defs/OptionalImports"},
            },
        },
    }


def _targets_schema(definitions: dict[str, Any], name: str) -> JsonObject:
    model = definitions[name]
    fields = model["properties"]
    definitions[name + "Target"] = {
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
        "items": {"$ref": f"#/$defs/{name}Target"},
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
