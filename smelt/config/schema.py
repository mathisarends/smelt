import re
from copy import deepcopy
from typing import Any

from smelt.config.models import TEST_PARAMETERS, PackagePolicy, SmeltConfig

SCHEMA_ID = (
    "https://raw.githubusercontent.com/mathisarends/smelt/main/smelt.schema.json"
)
_RELEASE = re.compile(r"\d+\.\d+\.\d+")
_MODELINE = re.compile(
    r"^(# yaml-language-server: \$schema=)"
    r"https://raw\.githubusercontent\.com/mathisarends/smelt/v\d+\.\d+\.\d+/smelt\.schema\.json",
    re.MULTILINE,
)


def schema_url(version: str) -> str:
    """The schema published with a release; the main branch's for other builds."""
    if _RELEASE.fullmatch(version) is None:
        return SCHEMA_ID
    return f"https://raw.githubusercontent.com/mathisarends/smelt/v{version}/smelt.schema.json"


def update_schema_url(text: str, version: str) -> str:
    """Point an editor modeline at ``version``; other schema locations stay as written."""
    return _MODELINE.sub(lambda match: match[1] + schema_url(version), text)


def config_json_schema() -> dict[str, Any]:
    schema = SmeltConfig.model_json_schema()
    # Bases are policy fragments; required fields are checked after composition.
    schema.pop("required", None)
    for definition in schema.get("$defs", {}).values():
        definition.pop("required", None)
    # An entry sets max, or explains its severity with a reason.
    schema["$defs"]["RuleOverride"]["anyOf"] = [
        *(
            {"required": [name]}
            for name in (
                "max",
                "min_keys",
                "reason_pattern",
                "min_modules",
                "repeated_cleanup",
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
    # Member configs are separate files; the root never writes them inline.
    schema["properties"].pop("members", None)
    for name in ("MemberConfig", "MemberProjectConfig"):
        schema.get("$defs", {}).pop(name, None)
    # Root and member files share the editor schema.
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
        "description": "The bases this file builds on, applied in order before it: a local file relative to this file, or pkg:<package>/<file> for a file of a package installed beside smelt. Mappings merge; lists replace. All project paths remain relative to the selected workspace config.",
    }
    # Allow the short forms `third_party: allow | deny`.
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
    """Constrain versioned files and allow either syntax in an unversioned base."""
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
        "description": "Default for external imports in each layer. A local third_party.default replaces it.",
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


def _targets_schema(definitions: dict[str, Any], name: str) -> dict[str, Any]:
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
                            "reason": {
                                "type": "string",
                                "minLength": 1,
                                "pattern": r"\S",
                            },
                        },
                    },
                ],
            }
