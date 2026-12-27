from __future__ import annotations

import json
from functools import cached_property
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, TypedDict, cast

from smelt.analysis.context import Index
from smelt.diagnostics.fixes import FixAvailability
from smelt.diagnostics.violation import Category

from .activation import POLICIES
from .base import Integration, RuleSet
from .project import project_rules

if TYPE_CHECKING:
    from smelt.config import LoadedConfig

    from .activation import PolicyActivation
    from .base import RuleContract, RuleDoc


class CatalogActivation(TypedDict):
    description: str
    option: str | None
    required: bool


class CatalogEntry(TypedDict):
    target: str
    code: str
    name: str
    category: str
    requires: list[str]
    enabled_by_default: bool
    architecture_scoped: bool
    scope: str
    fix_availability: str
    summary: str
    config: list[str]
    before_edit: bool
    instruction: str
    activation: CatalogActivation | None
    integration: NotRequired[str]
    import_roots: NotRequired[list[str]]


_IMPLEMENTATIONS = (
    "smelt.rules.dependencies.permissions:ForbiddenImporter",
    "smelt.rules.dependencies.permissions:ForbiddenSymbolImport",
    "smelt.rules.dependencies.optional:EagerOptionalImport",
    "smelt.rules.dependencies.layers:ForbiddenLayerDependency",
    "smelt.rules.dependencies.features:CrossFeatureImport",
    "smelt.rules.dependencies.cycles:ImportCycle",
    "smelt.rules.dependencies.features:SharedImportsFeature",
    "smelt.rules.dependencies.composition_root:CompositionRootLeak",
    "smelt.rules.dependencies.interfaces:PrivateModuleImport",
    "smelt.rules.dependencies.fanout:PackageImportFanout",
    "smelt.rules.dependencies.facades:FacadeExportGap",
    "smelt.rules.dependencies.module_fanout:ModuleImportFanout",
    "smelt.rules.dependencies.member_boundaries:MemberBoundary",
    "smelt.rules.dependencies.member_boundaries:UndeclaredMemberDependency",
    "smelt.rules.structure.layout:UnknownLayer",
    "smelt.rules.structure.naming:ModuleNameConvention",
    "smelt.rules.structure.layout:UnclassifiedModule",
    "smelt.rules.structure.coverage:IncompleteCoverage",
    "smelt.rules.structure.contracts:MissingRequiredModule",
    "smelt.rules.structure.import_style:ImportStyle",
    "smelt.rules.structure.headers:ModuleDocstringConvention",
    "smelt.rules.structure.headers:ForbiddenFutureAnnotations",
    "smelt.rules.structure.headers:RedundantFutureAnnotations",
    "smelt.rules.structure.ordering:PublicDefinitionsFirst",
    "smelt.rules.structure.assignments:BundledInstanceAssignment",
    "smelt.rules.structure.explicit_else:PreferExplicitElse",
    "smelt.rules.structure.type_dispatch:PreferMatchTypeDispatch",
    "smelt.rules.structure.members:PreferPrivateSymbol",
    "smelt.rules.structure.members:InternalStaticHelper",
    "smelt.rules.structure.local_helpers:MisplacedLocalHelper",
    "smelt.rules.structure.nested_classes:ForbiddenNestedClass",
    "smelt.rules.structure.members:UnusedDefinition",
    "smelt.rules.structure.enum_values:RedundantStrEnumValue",
    "smelt.rules.structure.package_imports:PreferPackageImport",
    "smelt.rules.structure.none_defaults:ImplicitOptionalDefault",
    "smelt.rules.structure.broad_suppress:ForbiddenBroadSuppress",
    "smelt.rules.structure.optional_collections:RedundantOptionalCollection",
    "smelt.rules.structure.navigation:DeepObjectNavigation",
    "smelt.rules.structure.naming:ForbiddenClassAffix",
    "smelt.rules.structure.error_names:PreferErrorName",
    "smelt.rules.structure.discriminators:PreferStrEnumDiscriminator",
    "smelt.rules.structure.call_order:CallerBeforeCallee",
    "smelt.rules.structure.exports:PackageOnlyDunderAll",
    "smelt.rules.structure.file_naming:FileNameConvention",
    "smelt.rules.structure.documents:ExcessDocumentWords",
    "smelt.rules.structure.documents:ExcessParagraphWords",
    "smelt.rules.structure.documents:MissingDocumentBudget",
    "smelt.rules.structure.instructions:ExcessInstructionWords",
    "smelt.rules.structure.workspace_layout:WorkspaceLayoutConvention",
    "smelt.rules.structure.constants:PrivateClassConstant",
    "smelt.rules.structure.naming:RedundantModuleName",
    "smelt.rules.structure.naming:DuplicateModulePrefix",
    "smelt.rules.structure.naming:ExcessModuleNameParts",
    "smelt.rules.structure.context_managers:DeprecatedAsyncContextmanagerReturn",
    "smelt.rules.structure.literal_types:DuplicateLiteralType",
    "smelt.rules.structure.literal_types:DuplicateEnumLiteral",
    "smelt.rules.structure.literal_aliases:PreferStrEnumAlias",
    "smelt.rules.structure.private_access:ForeignPrivateAccess",
    "smelt.rules.structure.call_arguments:ForbiddenGeneratorUnpacking",
    "smelt.rules.structure.call_arguments:InlineAggregateArgument",
    "smelt.rules.structure.call_arguments:InlineAwaitArgument",
    "smelt.rules.structure.call_arguments:InlineComprehensionArgument",
    "smelt.rules.structure.call_arguments:InlineConditionalArgument",
    "smelt.rules.structure.call_receivers:InlineConstructorReceiver",
    "smelt.rules.structure.enum_styles:StrEnumValueConvention",
    "smelt.rules.structure.aliases:RedundantNameAlias",
    "smelt.rules.structure.parameters:ExcessPositionalParameters",
    "smelt.rules.structure.annotation_quotes:PreferDeferredAnnotations",
    "smelt.rules.structure.generic_syntax:PreferInlineTypeParameters",
    "smelt.rules.structure.self_returns:PreferSelfReturn",
    "smelt.rules.structure.type_aliases:PreferTypeStatement",
    "smelt.rules.structure.tuples:AnonymousTupleType",
    "smelt.rules.structure.dict_returns:AnonymousDictType",
    "smelt.rules.structure.key_lookups:ExcessLiteralKeyLookups",
    "smelt.rules.structure.parallel_mappings:ParallelMappingFields",
    "smelt.rules.structure.kwargs:ImplicitKeywordContract",
    "smelt.rules.structure.mapping_keys:PreferNamedMappingKey",
    "smelt.rules.structure.narrow_strings:PreferNarrowStringParameter",
    "smelt.rules.structure.str_dispatch:PreferStrEnumDispatch",
    "smelt.rules.structure.untyped_fields:UntypedDictField",
    "smelt.rules.structure.untyped_returns:UntypedDictReturn",
    "smelt.rules.structure.delegates:RedundantPrivateDelegate",
    "smelt.rules.structure.stateful_dataclasses:StatefulDataclass",
    "smelt.rules.structure.dataclass_options:MissingDataclassOption",
    "smelt.rules.structure.duplicate_classes:DuplicateClassName",
    "smelt.rules.structure.narrowing_asserts:DuplicateNarrowingAssert",
    "smelt.rules.structure.duplicate_functions:DuplicateFunction",
    "smelt.rules.structure.durations:ImplicitDurationUnit",
    "smelt.rules.structure.project_bases:PreferProjectBaseClass",
    "smelt.rules.structure.domain_exceptions:PreferDomainException",
    "smelt.rules.structure.conditional_expressions:NestedConditionalExpression",
    "smelt.rules.structure.numeric_factors:RepeatedNumericFactor",
    "smelt.rules.structure.boolean_conditions:ExcessBooleanTerms",
    "smelt.rules.structure.boolean_conditions:ExcessBooleanNesting",
    "smelt.rules.structure.branch_statements:ExcessBranchStatements",
    "smelt.rules.structure.comprehensions:ComplexComprehension",
    "smelt.rules.structure.constructors:ConstructorLogic",
    "smelt.rules.structure.constructors:ExcessConstructorParameters",
    "smelt.rules.structure.frozen_collections:MutableFieldInFrozenDataclass",
    "smelt.rules.structure.parallel_fields:ParallelRecordFields",
    "smelt.rules.structure.loop_collections:LoopInvariantCollection",
    "smelt.rules.structure.attribute_reflection:RedundantGetattr",
    "smelt.rules.structure.unpacking:ConditionalDictUnpacking",
    "smelt.rules.structure.dict_lookups:InlineDictLookup",
    "smelt.rules.structure.parameter_groups:DuplicateParameterGroup",
    "smelt.rules.structure.private_definitions:ExcessPrivateDefinitions",
    "smelt.rules.structure.exports:ReexportOnlyModule",
    "smelt.rules.structure.reexport_convention:ReexportConvention",
    "smelt.rules.structure.deep_reexports:DeepPackageReexport",
    "smelt.rules.structure.foreign_reexports:ForeignPackageReexport",
    "smelt.rules.structure.headers:MisplacedModuleLogger",
    "smelt.rules.structure.headers:ModuleLoggerNameConvention",
    "smelt.rules.structure.comments:RedundantComment",
    "smelt.rules.structure.comments:ForbiddenComment",
    "smelt.rules.structure.docstrings:ForbiddenDocstring",
    "smelt.rules.testing.location:MisplacedTestFile",
    "smelt.rules.testing.private_access:PrivateTestAccess",
    "smelt.rules.testing.imports:ForbiddenTestImport",
    "smelt.rules.testing.mocking:ForbiddenTestMock",
    "smelt.rules.testing.mocking:StringPatchTarget",
    "smelt.rules.testing.mocking:ExcessiveTestPatches",
    "smelt.rules.testing.mocking:DuplicateTestDouble",
    "smelt.rules.testing.mocking:MissingMockSpec",
    "smelt.rules.testing.mocking:StubbedSubject",
    "smelt.rules.testing.outcomes:TestWithoutOutcomeCheck",
    "smelt.rules.testing.outcomes:TestOnlyChecksPossiblyEmptyData",
    "smelt.rules.testing.outcomes:EchoedExpectation",
    "smelt.rules.testing.outcomes:OpaqueAssertion",
    "smelt.rules.testing.timing:UnboundedTestWait",
    "smelt.rules.testing.timing:RealTimeWait",
    "smelt.rules.testing.timing:ElapsedTimeAssertion",
    "smelt.rules.testing.cases:IndependentTestCaseLoop",
    "smelt.rules.testing.cleanup:InlineTestCleanup",
    "smelt.rules.testing.awaits:AsyncMockWithoutAwaitCheck",
    "smelt.rules.testing.randomness:NondeterministicTestData",
    "smelt.rules.testing.skips:MissingSkipReason",
    "smelt.rules.integrations.dishka.providers:RedundantDishkaProvider",
    "smelt.rules.integrations.fastapi.route_contracts:MissingRouteContract",
    "smelt.rules.integrations.fastapi.router_names:RedundantRouterName",
    "smelt.rules.integrations.fastapi_canon.router_contracts:FastapiCanonContractInRouter",
    "smelt.rules.integrations.fastapi_canon.empty_response:PreferEmptyResponse",
    "smelt.rules.integrations.pydantic.frozen:MutableFieldInFrozenModel",
    "smelt.rules.integrations.fastapi_canon.names:RedundantServerName",
    "smelt.rules.integrations.fastapi_canon.names:RedundantChannelName",
    "smelt.rules.annotated:DuplicateAnnotatedType",
    "smelt.rules.structure.duplicate_enums:DuplicateStrEnum",
    "smelt.rules.structure.discriminator_names:DiscriminatorNameConvention",
    "smelt.rules.structure.discriminator_positions:MisplacedDiscriminator",
    "smelt.rules.exclusive_flags:MutuallyExclusiveBooleanParameters",
    "smelt.rules.integrations.pydantic.adapter_names:TypeAdapterNamingConvention",
    "smelt.rules.integrations.pydantic.models:PreferPydanticModel",
    "smelt.rules.integrations.pydantic.copies:PreferCopyReplace",
    "smelt.rules.integrations.pydantic.environment_reads:PreferSettings",
    "smelt.rules.integrations.pydantic.settings:SecretSettingsField",
    "smelt.rules.integrations.pytest.expected_errors:BundledExceptionCases",
    "smelt.rules.integrations.pytest.fixtures:DuplicateFixtureName",
    "smelt.rules.integrations.pytest.parametrization:MissingCaseId",
    "smelt.rules.integrations.pytest.parametrization:ParameterDependentBranch",
    "smelt.rules.integrations.pytest.parametrization:RedundantParametrization",
    "smelt.rules.meta:UnusedAllowance",
    "smelt.rules.meta:UnusedSuppression",
    "smelt.rules.meta:SuppressionWithoutReason",
    "smelt.rules.meta:MissingToolSuppressionReason",
    "smelt.rules.meta:ResolvedDebt",
    "smelt.rules.meta:MissingRulePolicy",
    "smelt.rules.meta:UnknownProjectRulePackage",
    "smelt.rules.meta:UnusedProjectRuleExclusion",
    "smelt.rules.meta:EmptyProjectRuleScope",
    "smelt.rules.meta:EmptyProjectRuleTarget",
    "smelt.rules.meta:UncoveredPackageFacade",
)


def catalog_metadata() -> list[CatalogEntry]:
    entries = []
    for rule in sorted(_builtin_rules(), key=lambda rule: rule.code):
        entry: CatalogEntry = {
            "target": f"{type(rule).__module__}:{type(rule).__name__}",
            "code": rule.code,
            "name": rule.name,
            "category": rule.category.value,
            "requires": sorted(index.value for index in rule.requires),
            "enabled_by_default": rule.enabled_by_default,
            "architecture_scoped": getattr(rule, "architecture_scoped", False),
            "scope": getattr(rule, "scope", "source"),
            "fix_availability": getattr(
                rule, "fix_availability", FixAvailability.NONE
            ).value,
            "summary": rule.summary,
            "config": list(rule.config),
            "before_edit": rule.explain().before_edit,
            "instruction": rule.explain().canonical,
            "activation": _activation_metadata(POLICIES.get(rule.code)),
        }
        if rule.integration is not None:
            entry["integration"] = rule.integration.value
            entry["import_roots"] = sorted(rule.import_roots)
        entries.append(entry)
    return entries


def build_rule_set(
    loaded: LoadedConfig | None = None, *, lazy: bool = False
) -> RuleSet:
    custom = project_rules(loaded) if loaded else []
    if lazy:
        entries = json.loads(
            Path(__file__).with_name("catalog.json").read_text(encoding="utf-8")
        )
        rules: list[RuleContract] = [_LazyRule(entry) for entry in entries]
    else:
        rules = _builtin_rules()
    return RuleSet(tuple(sorted([*rules, *custom], key=lambda rule: rule.code)))


def _load(target: str) -> RuleContract:
    module, name = target.split(":")
    return cast("RuleContract", getattr(import_module(module), name)())


class _LazyRule:
    def __init__(self, metadata: CatalogEntry) -> None:
        self.code = str(metadata["code"])
        self.name = str(metadata["name"])
        self.category = Category(metadata["category"])
        self.integration = (
            Integration(metadata["integration"]) if "integration" in metadata else None
        )
        self.import_roots = frozenset(metadata.get("import_roots", ()))
        self.requires = frozenset(Index(value) for value in metadata["requires"])
        self.scope = str(metadata["scope"])
        self.enabled_by_default = bool(metadata["enabled_by_default"])
        self.activation = POLICIES.get(self.code)
        self.architecture_scoped = bool(metadata["architecture_scoped"])
        self.fix_availability = FixAvailability(metadata["fix_availability"])
        self.summary = str(metadata["summary"])
        self.config = tuple(metadata["config"])
        self._target = str(metadata["target"])

    def explain(self) -> RuleDoc:
        return self._implementation.explain()

    @cached_property
    def _implementation(self) -> RuleContract:
        return _load(self._target)


def _activation_metadata(
    activation: PolicyActivation | None,
) -> CatalogActivation | None:
    if activation is None:
        return None
    return {
        "description": activation.description,
        "option": activation.option,
        "required": activation.required,
    }


def _builtin_rules() -> list[RuleContract]:
    return [_load(target) for target in _IMPLEMENTATIONS]
