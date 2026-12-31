from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from smelt.analysis.contracts import ContractBrief, ResolvedContract
from smelt.diagnostics.coverage import CoverageReport
from smelt.diagnostics.violation import RuleDomain

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from smelt.config import LoadedConfig
    from smelt.config.documents import JsonObject
    from smelt.config.extensions import ExtensionSource
    from smelt.config.input_model import InputModel
    from smelt.config.models import SmeltConfig


_SUMMARY = (
    "complete",
    "counts",
    "scan_roots",
    "unexplained_exclusions",
    "discovery_errors",
)


def effective_coverage(
    loaded: LoadedConfig, facts: Mapping[str, Any], *, domain: RuleDomain | None = None
) -> CoverageReport:
    config = loaded.config
    project = config.project
    architecture = config.architecture
    report = {
        "mode": "strict"
        if domain != RuleDomain.STYLE and config.strict_coverage
        else "configured",
        "architecture_configured": bool(
            architecture.has_layout
            or any(member.governs_architecture for member in config.members.values())
        ),
        **{key: facts[key] for key in _SUMMARY},
        "policy_hash": policy_hash(config, extensions=loaded.extensions),
        "rules": config.model_dump(mode="json")["rules"],
        "root_packages": list(project.root_packages),
        "source_roots": list(project.source_roots),
        "test_roots": list(project.test_roots),
        "exclude": list(project.exclude_patterns),
        "exclusions": [_json_value(entry) for entry in project.exclude],
        "omitted_workspace_members": facts["omitted_workspace_members"],
        "member_architectures": {
            path: list(member.packages)
            for path, member in config.members.items()
            if member.governs_architecture
        },
        "member_boundaries": {
            pattern: policy.model_dump(mode="json")
            for pattern, policy in architecture.members.items()
        },
        "modules": facts["modules"],
        "exempt": {
            "composition_root": list(architecture.composition_root),
            "wiring": list(architecture.wiring),
        },
        "third_party": architecture.model_dump(mode="json")["third_party"],
        "imports": architecture.import_graph.model_dump(mode="json"),
        "cross_feature": architecture.cross_feature.to_json(),
        "contracts": [
            _contract_brief(config, entry).to_json() for entry in facts["contracts"]
        ],
        "python_targets": facts["python_targets"],
        "tests": {
            **config.tests.model_dump(mode="json"),
            "layout": config.tests.layout,
            "mirror": config.tests.mirror,
        },
        "inventory": facts["inventory"],
    }
    if project.workspace == "uv":
        report["scope"] = "workspace"
    if "allowance_usage" in facts:
        report["allowance_usage"] = facts["allowance_usage"]
    if "ignores" in facts:
        report["ignores"] = facts["ignores"]
    if "unjudged_ignores" in facts:
        report["unjudged_ignores"] = facts["unjudged_ignores"]
    if "unresolved_imports" in facts:
        report["unresolved_imports"] = facts["unresolved_imports"]
    if "ordering" in facts:
        report["ordering"] = facts["ordering"]
    if "test_quality" in facts:
        report["test_quality"] = {
            "mode": "syntactic",
            **facts["test_quality"],
            "fixture_traversal": False,
            "fixture_return_annotations": True,
            "fixture_return_inference": "consistent known constructor/alias or fixed tuple; no execution",
            "operation_families": [
                "unittest.mock",
                "pytest-mock",
                "pytest.MonkeyPatch.setattr/delattr",
            ],
            "instance_provenance": [
                "constructor",
                "annotation",
                "fixture-return",
                "fixture-inferred",
            ],
        }
    return CoverageReport(report)


def policy_hash(
    config: SmeltConfig, *, extensions: tuple[ExtensionSource, ...] = ()
) -> str:
    policy = config.model_dump(mode="json")
    if extensions:
        policy["extension_sources"] = extensions
    elif not config.extensions:
        policy.pop("extensions", None)
    _drop_unset_options(policy, config)
    _drop_unset_layout(policy)
    if len(config.rule_layers) > 1:
        policy["rule_layers"] = [
            {key: _json_value(value) for key, value in layer.items()}
            for layer in config.rule_layers
        ]
    payload = json.dumps(policy, sort_keys=True)
    return "sha256:" + hashlib.sha256(payload.encode()).hexdigest()[:16]


def _drop_unset_options(policy: dict[str, Any], config: SmeltConfig) -> None:
    architecture = policy["architecture"]
    if not config.structure.canonical_exports:
        architecture.pop("canonical_exports", None)
    if config.architecture.import_graph.type_checking_cycles == "include":
        architecture["import_graph"].pop("type_checking_cycles", None)
    if not config.members:
        policy.pop("members", None)
    if not config.architecture.members:
        architecture.pop("members", None)
    if config.project.workspace is None:
        policy["project"].pop("workspace", None)


def _drop_unset_layout(policy: dict[str, Any]) -> None:
    members = policy.get("members", {}).values()
    for owner in (policy, *members):
        if owner["architecture"] is None:
            continue
        if owner["architecture"]["layer_access"] == "exact":
            owner["architecture"].pop("layer_access")
        for layer in owner["architecture"]["layers"].values():
            if not layer["modules"]:
                layer.pop("modules")
        cross_feature = owner["architecture"]["cross_feature"]
        for key in ("dependencies", "exposes"):
            if not cross_feature[key]:
                cross_feature.pop(key)


def _contract_brief(config: SmeltConfig, entry: Mapping[str, Any]) -> ContractBrief:
    name = entry["name"]
    return ContractBrief(
        ResolvedContract(name, entry["package"], config.structure.contracts[name]),
        missing=tuple(entry["missing"]),
        missing_public=tuple(entry["missing_public"]),
    )


def _json_value(value: str | InputModel) -> JsonValue:
    if isinstance(value, str):
        return value
    document: JsonObject = value.model_dump(mode="json")
    return document
