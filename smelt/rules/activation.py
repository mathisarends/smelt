"""Typed, declarative policy metadata for configuration-driven rules.

The metadata names the policy a rule reads. Declaring that policy enables the
rule at its catalog severity, so a configured option cannot go unchecked; a
rules entry changes the severity or turns the rule off. Naming a rule whose
required policy is missing is a configuration error. An optional policy set
only in a style override enables its rule in that package.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    from smelt.analysis.contracts import PolicyOption
    from smelt.config.models import PackagePolicy, SmeltConfig


@dataclass(frozen=True, slots=True)
class PolicyActivation:
    description: str
    matches: Callable[[SmeltConfig], bool]
    option: PolicyOption | None = None
    """The structure or contract option whose scope limits the activation."""
    required: bool = True
    """False when built-in defaults let the rule run without its policy."""
    accept: Callable[[Any], bool] | None = None
    """Which values of ``option`` declare the policy."""


@dataclass(frozen=True, slots=True)
class PolicyRequirement:
    """A policy a rule needs to find anything, which does not enable the rule.

    Unlike a ``PolicyActivation``, declaring the policy leaves the rule off, so
    checks that pass today keep passing. Enabling the rule without the policy is
    a warning (meta/missing-rule-policy), not a configuration error.
    """

    description: str
    matches: Callable[[SmeltConfig], bool]


def option_policy(
    option: PolicyOption,
    description: str,
    accept: Callable[[Any], bool] = lambda value: value is not None,
    *,
    required: bool = True,
) -> PolicyActivation:
    """A policy option set under style or in any style override."""
    return PolicyActivation(
        description,
        lambda config: any(
            accept(getattr(policy, option)) for policy in _policies(config)
        ),
        option,
        required,
        accept,
    )


def _policies(config: SmeltConfig) -> tuple[PackagePolicy, ...]:
    return (config.structure, *config.structure.contracts.values())


POLICIES = {
    "layout/file-name-convention": PolicyActivation(
        "style.file_naming selects a canonical YAML extension or Compose basename.",
        lambda config: (
            config.structure.file_naming.yaml_extension is not None
            or config.structure.file_naming.compose_basename is not None
        ),
    ),
    "layout/workspace-layout-convention": PolicyActivation(
        "project.workspace is uv and project.workspace_layout selects flat or src.",
        lambda config: (
            config.project.workspace == "uv"
            and config.project.workspace_layout is not None
        ),
    ),
    "architecture/forbidden-importer": PolicyActivation(
        "architecture.importers specifies who may directly import a dependency.",
        lambda config: bool(config.architecture.importers),
    ),
    "api/forbidden-symbol-import": PolicyActivation(
        "A package restricts named imports from a public entry point for specific consumers.",
        lambda config: any(
            contract.symbols for contract in config.structure.contracts.values()
        ),
    ),
    "architecture/eager-optional-import": PolicyActivation(
        "architecture.optional_imports declares entry modules and optional imports.",
        lambda config: bool(config.architecture.optional_imports),
    ),
    "architecture/forbidden-layer-dependency": PolicyActivation(
        "architecture.layers defines layer dependencies.",
        lambda config: bool(config.architecture.layers),
    ),
    "architecture/cross-feature-import": PolicyActivation(
        "architecture.features defines feature boundaries.",
        lambda config: config.architecture.features is not None,
    ),
    "architecture/shared-imports-feature": PolicyActivation(
        "architecture.shared or a layer module binding declares shared/central modules.",
        lambda config: bool(
            config.architecture.shared or config.architecture.has_module_bindings
        ),
    ),
    "architecture/composition-root-leak": PolicyActivation(
        "architecture.composition_root or architecture.wiring declares assembly boundaries.",
        lambda config: bool(
            config.architecture.composition_root or config.architecture.wiring
        ),
    ),
    "api/forbidden-module-import": PolicyActivation(
        "A package API declares public entry points, including an explicitly empty public list.",
        lambda config: any(
            contract.public is not None
            for contract in config.structure.contracts.values()
        ),
    ),
    "api/excess-package-import-paths": PolicyActivation(
        "A package API sets min_imports_to_bundle.",
        lambda config: any(
            contract.min_imports_to_bundle is not None
            for contract in config.structure.contracts.values()
        ),
    ),
    "api/missing-facade-export": PolicyActivation(
        "A package API sets min_importers_to_export.",
        lambda config: any(
            contract.min_importers_to_export is not None
            for contract in config.structure.contracts.values()
        ),
    ),
    "complexity/excess-module-imports": option_policy(
        "module_import_exemptions",
        "style or a package override sets module_import_exemptions.",
        required=False,
    ),
    "modeling/anonymous-dict-return": option_policy(
        "anonymous_dict_min_keys",
        "style or a package override sets anonymous_dict_min_keys.",
        required=False,
    ),
    "architecture/member-boundary": PolicyActivation(
        "architecture.members declares workspace member boundaries.",
        lambda config: bool(config.architecture.members),
    ),
    "architecture/undeclared-member-dependency": PolicyActivation(
        "project.workspace is uv; static member metadata declares dependencies.",
        lambda config: config.project.workspace == "uv",
    ),
    "layout/module-name-convention": PolicyActivation(
        "style.forbidden_names lists names or a policy forbids private modules.",
        lambda config: (
            bool(config.structure.forbidden_names)
            or any(policy.private_modules == "forbid" for policy in _policies(config))
        ),
    ),
    "modeling/forbidden-class-affix": option_policy(
        "forbidden_class_affixes",
        "style or a package override sets forbidden_class_affixes.",
        required=False,
    ),
    "api/missing-required-module": PolicyActivation(
        "A package API requires modules or named public entry points.",
        lambda config: any(
            contract.required or contract.public
            for contract in config.structure.contracts.values()
        ),
    ),
    "layout/import-style-convention": option_policy(
        "imports", "style or a package override sets imports."
    ),
    "layout/module-docstring-convention": option_policy(
        "module_docstrings",
        "style or a package override sets module_docstrings to require or forbid.",
        lambda value: value in {"forbid", "require"},
    ),
    "layout/forbidden-comment": option_policy(
        "comments",
        "style or a package override sets comments to forbid.",
        lambda value: value == "forbid",
    ),
    "typing/forbidden-future-annotations": option_policy(
        "future_annotations",
        "style or a package override sets future_annotations to forbid or when-needed.",
        lambda value: value in {"forbid", "when-needed"},
    ),
    "typing/redundant-future-annotations": option_policy(
        "future_annotations",
        "style or a package override sets future_annotations to when-needed.",
        lambda value: value == "when-needed",
    ),
    "idioms/prefer-match-type-dispatch": option_policy(
        "type_dispatch",
        "style or a package override sets type_dispatch.style to match.",
        lambda value: value is not None and value.style == "match",
    ),
    "visibility/prefer-private-symbol": option_policy(
        "public_attribute_boundary",
        "style or a package override sets public_attribute_boundary.",
        required=False,
    ),
    "visibility/foreign-private-access": option_policy(
        "private_attribute_boundary",
        "style or a package override sets private_attribute_boundary.",
        required=False,
    ),
    "complexity/excess-attribute-depth": option_policy(
        "navigation",
        "style or a package override sets navigation.",
        required=False,
    ),
    "modeling/str-enum-value-convention": option_policy(
        "str_enum_values",
        "style or a package override sets str_enum_values.",
        required=False,
    ),
    "modeling/missing-dataclass-option": option_policy(
        "dataclass_options",
        "style or a package override sets dataclass_options, including [].",
    ),
    "api/prefer-facade-import": option_policy(
        "third_party_reexports",
        "style or a package override lists third_party_reexports.",
        bool,
        required=False,
    ),
    "modeling/prefer-project-base-class": option_policy(
        "bases", "style or a package override sets bases, including {}."
    ),
    "modeling/prefer-domain-exception": option_policy(
        "errors", "style or a package override sets errors, including {}."
    ),
    "api/reexport-convention": option_policy(
        "reexports",
        "style or a package override sets reexports to all or alias.",
        lambda value: value in {"all", "alias"},
        required=False,
    ),
    "tests/misplaced-test": PolicyActivation(
        "tests.layout is mirror.", lambda config: config.tests.layout == "mirror"
    ),
    "tests/forbidden-mock": PolicyActivation(
        "tests.forbidden_mock_paths contains test path patterns.",
        lambda config: bool(config.tests.forbidden_mock_paths),
    ),
    "tests/inline-cleanup": PolicyActivation(
        "rules.tests/inline-cleanup.repeated_cleanup selects review of repeated lifecycle code.",
        lambda config: config.tests.repeated_cleanup is not None,
        required=False,
    ),
    "tests/excess-patches": PolicyActivation(
        "The tests/excess-patches entry sets max, including zero.",
        lambda config: config.max_patches_per_test is not None,
    ),
    "docs/excess-instruction-words": PolicyActivation(
        "The docs/excess-instruction-words entry sets max, including zero.",
        lambda config: config.max_instruction_words is not None,
    ),
}

# Requirements are code too, so a lazily loaded rule reads them from here.
REQUIREMENTS = {
    "tests/missing-mirror-test": PolicyRequirement(
        "tests.layout is mirror.", lambda config: config.tests.layout == "mirror"
    ),
}

# A framework rule reviews code written against one library, so a project that
# imports none of these top-level packages gives it nothing to review.
FRAMEWORK_IMPORTS = {
    "frameworks/fastapi-canon-contract-in-router": frozenset({"fastapi_canon"}),
    "frameworks/redundant-dishka-provider": frozenset({"dishka"}),
    "frameworks/prefer-pydantic-model": frozenset({"pydantic"}),
    "frameworks/prefer-secret-type": frozenset({"pydantic", "pydantic_settings"}),
    "frameworks/forbidden-settings-default": frozenset(
        {"pydantic", "pydantic_settings"}
    ),
}
