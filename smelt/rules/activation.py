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
    required: bool = True
    accept: Callable[[Any], bool] | None = None


def option_policy(
    option: PolicyOption,
    description: str,
    accept: Callable[[Any], bool] = lambda value: value is not None,
    *,
    required: bool = True,
) -> PolicyActivation:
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
    "layout/module-logger-name-convention": option_policy(
        "module_logger_name", "style or a package override sets module_logger_name."
    ),
    "layout/forbidden-comment": option_policy(
        "comments",
        "style or a package override sets comments to forbid.",
        lambda value: value == "forbid",
    ),
    "layout/forbidden-docstring": option_policy(
        "docstrings",
        "style or a package override sets docstrings to interfaces or forbid.",
        lambda value: value in {"interfaces", "forbid"},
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
    "tests/missing-case-id": PolicyActivation(
        "rules.tests/missing-case-id.max_string_length sets the limit for single-column text or bytes.",
        lambda config: config.tests.max_string_length is not None,
        required=False,
    ),
    "tests/parameter-dependent-branch": PolicyActivation(
        "rules.tests/parameter-dependent-branch.expected_values configures conditional expectations.",
        lambda config: config.tests.expected_values is not None,
        required=False,
    ),
    "tests/inline-cleanup": PolicyActivation(
        "rules.tests/inline-cleanup.repeated_cleanup selects review of repeated lifecycle code.",
        lambda config: config.tests.repeated_cleanup is not None,
        required=False,
    ),
    "tests/unbounded-wait": PolicyActivation(
        "rules.tests/unbounded-wait.polling_loops is true.",
        lambda config: config.tests.polling_loops is True,
        required=False,
    ),
    "tests/independent-case-loop": PolicyActivation(
        "rules.tests/independent-case-loop.exception_loops is true.",
        lambda config: config.tests.exception_loops is True,
        required=False,
    ),
    "tests/excess-patches": PolicyActivation(
        "The tests/excess-patches entry sets max, including zero.",
        lambda config: config.max_patches_per_test is not None,
    ),
    "docs/excess-document-words": PolicyActivation(
        "docs.budgets sets at least one file glob and word limit.",
        lambda config: bool(config.docs.budgets),
    ),
    "docs/excess-instruction-words": PolicyActivation(
        "The docs/excess-instruction-words entry sets max, including zero.",
        lambda config: config.max_instruction_words is not None,
    ),
}

FRAMEWORK_IMPORTS = {
    "fastapi-canon/contract-in-router": frozenset({"fastapi_canon"}),
    "fastapi-canon/prefer-empty-response": frozenset({"fastapi_canon"}),
    "fastapi/missing-route-contract": frozenset({"fastapi"}),
    "fastapi/redundant-router-name": frozenset({"fastapi", "fastapi_canon"}),
    "dishka/redundant-provider": frozenset({"dishka"}),
    "pydantic/prefer-model": frozenset({"pydantic"}),
    "pydantic/prefer-secret-type": frozenset({"pydantic", "pydantic_settings"}),
    "pydantic/forbidden-settings-default": frozenset({"pydantic", "pydantic_settings"}),
}
