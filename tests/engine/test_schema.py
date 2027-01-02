import re
from typing import Any

from smelt.diagnostics.violation import Category
from smelt.engine.schema import config_json_schema
from smelt.rules.registry import build_rule_set


def test_editor_schema_accepts_one_or_several_bases_and_policy_fragments() -> None:
    schema: dict[str, Any] = config_json_schema()

    single, several = schema["properties"]["extends"]["anyOf"]
    assert single == {"type": "string", "minLength": 1}
    assert several == {
        "type": "array",
        "items": single,
        "minItems": 1,
        "uniqueItems": True,
    }
    assert "required" not in schema
    assert "LayerConfig" not in schema["$defs"]


def test_editor_uses_the_current_placements_and_extras() -> None:
    schema: dict[str, Any] = config_json_schema()
    definitions = schema["$defs"]
    assert definitions["ConfigVersion"] == {"const": 6, "type": "integer"}
    assert schema["properties"]["architecture"]["$ref"] == "#/$defs/ArchitectureConfig"
    arch = definitions["ArchitectureConfig"]["properties"]
    assert {
        "root_paths",
        "feature_paths",
        "layer_modules",
        "third_party",
    } <= arch.keys()
    assert arch["layers"]["additionalProperties"]["type"] == "array"
    assert not {"importers", "default_third_party"} & arch.keys()
    assert "layer_paths" not in definitions["FeaturesConfig"]["properties"]
    assert definitions["OptionalImports"]["not"] == {
        "required": ["entries", "add_entries"]
    }
    assert definitions["StyleOverride"]["properties"]["rules"] == {
        "$ref": "#/$defs/SourceRuleSettings"
    }


def test_editor_rule_completion_uses_the_runtime_catalog_and_examples() -> None:
    schema: dict[str, Any] = config_json_schema()
    settings = schema["$defs"]["RuleSettings"]

    assert set(settings["properties"]) == (
        {rule.name for rule in build_rule_set().rules}
        | {family.value for family in Category}
        | {"ALL"}
    )
    assert settings["additionalProperties"] is False
    family, pattern = settings["patternProperties"]
    assert re.fullmatch(family, "example-sdk")
    assert re.fullmatch(pattern, "example-sdk/runner-name")
    assert not re.fullmatch(pattern, "example-sdk/bad_name")
    assert re.fullmatch(pattern, "project/forbidden-comment-language")
    assert not re.fullmatch(pattern, "project/bad_name")
    assert not re.fullmatch(pattern, "api/typo")
    assert settings["patternProperties"][pattern]["$ref"] == "#/$defs/RuleSetting"
    assert schema["$defs"]["RuleOverride"]["properties"].keys() == {"state", "reason"}
    for rule in build_rule_set().rules:
        reference = settings["properties"][rule.name]
        entry = schema["$defs"][reference["$ref"].removeprefix("#/$defs/")]
        assert reference.keys() == {"$ref"}
        if "anyOf" in entry:
            assert entry["anyOf"][0] == {"$ref": "#/$defs/RuleSwitch"}
            assert entry["anyOf"][1]["additionalProperties"] is False
        else:
            assert entry["$ref"] == "#/$defs/RuleSetting"
        assert entry["title"] == rule.code
        assert rule.explain().summary in entry["description"]
        assert rule.explain().bad in entry["markdownDescription"]
        assert rule.explain().good in entry["markdownDescription"]
    assert schema["$defs"]["StyleOverride"]["properties"]["rules"] == {
        "$ref": "#/$defs/SourceRuleSettings"
    }
    assert schema["$defs"]["RuleSwitch"]["enum"] == ["on", "off"]
    assert schema["$defs"]["BroadRuleSetting"]["anyOf"][0] == {"const": "off"}
    assert "severity" not in schema["$defs"]["RuleOverride"]["properties"]
    assert schema["$defs"]["RuleOverride"]["required"] == ["state", "reason"]


def test_editor_schema_offers_rule_parameters_and_exceptions() -> None:
    schema: dict[str, Any] = config_json_schema()
    definitions = schema["$defs"]
    assert "style" not in schema["properties"]
    assert "style" not in definitions["StyleOverride"]["properties"]
    assert "StyleConfig" not in definitions
    assert "MemberStyleConfig" not in definitions
    options = definitions["Rule.layout.forbidden-docstring"]["anyOf"][1]
    assert set(options["properties"]) == {
        "state",
        "reason",
        "except",
        "readers",
        "attribute_readers",
    }
    assert options["properties"]["except"]["items"] == {"const": "interfaces"}
    assert {"required": ["state", "reason"]} in options["anyOf"]
    assert {"required": ["except"]} in options["anyOf"]


def test_editor_schema_offers_extend_beside_the_plain_list() -> None:
    schema: dict[str, Any] = config_json_schema()
    definitions = schema["$defs"]
    names = definitions["Rule.layout.module-name-convention"]["anyOf"][1]["properties"][
        "forbidden_names"
    ]
    assert names["type"] == ["array", "object"]
    assert names["title"] == "Forbidden Names"
    assert names["required"] == ["extend"]
    assert names["properties"].keys() == {"extend"}
    affixes = definitions["Rule.modeling.forbidden-class-affix"]["anyOf"][1][
        "properties"
    ]["affixes"]
    assert affixes["title"] == "Forbidden Class Affixes"
    assert affixes["required"] == ["extend"]
    assert affixes["properties"].keys() == {"extend"}
    cycles = definitions["ImportsConfig"]["properties"]["cycles"]
    assert cycles["properties"]["extend"]["items"] == cycles["items"]


def test_editor_schema_does_not_advertise_removed_switches() -> None:
    schema: dict[str, Any] = config_json_schema()

    assert "preset" not in schema["properties"]
    tests = schema["$defs"]["TestsConfig"]["properties"]
    assert not any(key.startswith(("review_", "require_")) for key in tests)
    assert "enabled" not in schema["$defs"]["OrderingConfig"]["properties"]
    contract = schema["$defs"]["StyleOverride"]["properties"]
    assert (
        not {"member_visibility", "static_methods", "instance_assignments"}
        & contract.keys()
    )


def test_package_completion_and_runtime_rule_scope_agree() -> None:
    schema: dict[str, Any] = config_json_schema()
    source = schema["$defs"]["SourceRuleSettings"]["properties"]

    source_rules = [
        rule
        for rule in build_rule_set().rules
        if getattr(rule, "scope", "source") == "source"
    ]
    assert set(source) == (
        {rule.name for rule in source_rules}
        | {rule.category.value for rule in source_rules}
        | {"ALL", "project"}
    )
    assert (
        schema["$defs"]["SourceRuleSettings"]["patternProperties"]
        == schema["$defs"]["RuleSettings"]["patternProperties"]
    )
    assert "tests" not in source
    assert "tests/unbounded-wait" not in source["ALL"]["description"]
    assert "architecture/uncovered-source" not in source["architecture"]["description"]
    assert "visibility/prefer-private-symbol" in source
    assert "tests/unbounded-wait" not in source
    assert "architecture/uncovered-source" not in source


def test_editor_documentation_leaves_the_rationale_to_explain() -> None:
    schema: dict[str, Any] = config_json_schema()
    rule = next(
        rule
        for rule in build_rule_set().rules
        if rule.name == "visibility/prefer-private-symbol"
    )
    reference = schema["$defs"]["RuleSettings"]["properties"][rule.name]
    entry = schema["$defs"][reference["$ref"].removeprefix("#/$defs/")]

    doc = rule.explain()
    explain = f"Run `smelt explain {rule.name} --verbose`"
    assert entry["description"].startswith(f"{doc.summary} {explain}")
    assert doc.rationale not in entry["markdownDescription"]
    assert entry["markdownDescription"].startswith(f"{doc.summary}\n\n**Problem**")
    assert doc.fix in entry["markdownDescription"]
    assert explain in entry["markdownDescription"]


def test_package_completion_reuses_the_rule_definitions() -> None:
    schema: dict[str, Any] = config_json_schema()
    definitions = schema["$defs"]
    rules = definitions["RuleSettings"]["properties"]
    source = definitions["SourceRuleSettings"]["properties"]

    shared = {name for name in source if "/" in name}
    assert shared
    assert all(source[name] == rules[name] for name in shared)
    assert all(rules[name].keys() == {"$ref"} for name in shared)


def test_rule_entries_only_allow_parameters_owned_by_the_rule() -> None:
    schema: dict[str, Any] = config_json_schema()
    definitions = schema["$defs"]
    rules = {
        name: definitions[entry["$ref"].removeprefix("#/$defs/")]
        for name, entry in definitions["RuleSettings"]["properties"].items()
        if "/" in name
    }
    parameters = {
        name: set(definition["anyOf"][1]["properties"]) - {"state", "reason"}
        for name, definition in rules.items()
        if "anyOf" in definition
    }
    assert parameters["modeling/anonymous-tuple-record"] == {"min_items"}
    assert parameters["modeling/anonymous-dict-return"] == {"min_keys"}
    assert parameters["complexity/excess-positional-parameters"] == {"max"}
    assert parameters["complexity/excess-module-imports"] == {"max", "exemptions"}
    assert parameters["layout/import-style-convention"] == {
        "style",
        "max_relative_level",
    }
    assert parameters["tests/inline-cleanup"] == {"repeated_cleanup"}
    assert parameters["tests/parameter-dependent-branch"] == {"expected_values"}
    assert parameters["tests/missing-case-id"] == {"max_string_length"}
    assert parameters["layout/forbidden-nested-class"] == {"tests"}
    assert "layout/forbidden-comment" not in parameters
    broad = definitions["BroadRuleSetting"]["anyOf"][1]
    assert broad["properties"] == {"state": {"const": "off"}}
