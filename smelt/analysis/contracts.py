from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from smelt.config.models import POLICY_OPTIONS, PackageContract
from smelt.config.patterns import module_matches
from smelt.model import is_within

if TYPE_CHECKING:
    from collections.abc import Iterator

    from smelt.config.documents import JsonObject
    from smelt.config.input_model import FrozenInputModel
    from smelt.config.models import (
        ImportStyleConfig,
        OrderingConfig,
        StructureConfig,
        TypeDispatchConfig,
    )

    from .files import FileIndex

_PROJECT_POLICY = "style"

type PolicyOption = Literal[
    "imports",
    "reexports",
    "module_docstrings",
    "discriminator_name",
    "discriminator_position",
    "module_logger_name",
    "comments",
    "docstrings",
    "docstring_readers",
    "attribute_docstring_readers",
    "future_annotations",
    "private_modules",
    "forbidden_class_affixes",
    "public_attribute_boundary",
    "private_attribute_boundary",
    "ordering",
    "type_dispatch",
    "max_positional_parameters",
    "max_module_imports",
    "max_module_name_parts",
    "module_import_exemptions",
    "max_boolean_terms",
    "max_boolean_nesting",
    "max_branch_statements",
    "max_comprehension_loops",
    "max_constructor_decisions",
    "max_constructor_parameters",
    "anonymous_dict_min_keys",
    "anonymous_tuple_min_items",
    "max_private_definitions",
    "str_enum_values",
    "dataclass_options",
    "bases",
    "third_party_reexports",
    "errors",
    "navigation",
]


class OverridePriority(NamedTuple):
    package_length: int
    specificity: int
    declaration_order: int


@dataclass(frozen=True, slots=True)
class ResolvedContract:
    name: str
    package: str
    spec: PackageContract

    @property
    def priority(self) -> OverridePriority:
        order = self.spec.override_order
        specificity = -self.spec.match.count("*") if order else 0
        return OverridePriority(len(self.package), specificity, order)

    @property
    def project_wide(self) -> bool:
        return not self.package

    @property
    def origin(self) -> str:
        return _PROJECT_POLICY if self.project_wide else f'contract "{self.name}"'

    def qualify(self, relative: str) -> str:
        return self.package if relative == "." else f"{self.package}.{relative}"

    @property
    def public(self) -> tuple[str, ...] | None:
        if self.spec.public is None:
            return None
        return tuple(self.qualify(entry) for entry in self.spec.public)

    def exposes(self, module: str) -> bool:
        public = self.public
        return public is None or any(
            module_matches(pattern, module) for pattern in public
        )


@dataclass(frozen=True, slots=True)
class OptionBrief:
    contract: str
    package: str | None
    policy: str

    def to_json(self) -> dict[str, str | None]:
        return {
            "contract": self.contract,
            "package": self.package,
            "policy": self.policy,
        }


@dataclass(frozen=True, slots=True)
class PolicyBrief[PolicyT: FrozenInputModel]:
    contract: str
    package: str | None
    policy: PolicyT

    def to_json(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "package": self.package,
            **self.policy.model_dump(mode="json", by_alias=True),
        }


@dataclass(frozen=True, slots=True)
class ContractBrief:
    contract: ResolvedContract
    missing: tuple[str, ...]
    missing_public: tuple[str, ...]
    module: str | None = None

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(
            self.contract.qualify(entry) for entry in self.contract.spec.required
        )

    @property
    def target_public(self) -> bool | None:
        if (
            not self.module
            or not is_within(self.module, self.contract.package)
            or self.contract.public is None
        ):
            return None
        return self.contract.exposes(self.module)

    def to_json(self) -> dict[str, Any]:
        contract = self.contract
        spec = contract.spec
        description: dict[str, Any] = {
            "name": contract.name,
            "package": contract.package,
            "match": spec.match,
            "rules": spec.model_dump(mode="json", include={"rules"})["rules"],
            "required": list(self.required),
            "missing": list(self.missing),
            "public": list(contract.public) if contract.public is not None else None,
            "missing_public": list(self.missing_public),
        }
        if spec.test_access != "public":
            description["test_access"] = spec.test_access
        if spec.public_symbols:
            description["public_symbols"] = [
                {
                    "names": [f"{contract.package}.{name}" for name in entry.names],
                    "reason": entry.reason,
                }
                for entry in spec.public_symbols
            ]
        sections = {
            "type_dispatch": spec.type_dispatch,
            "errors": spec.errors,
            "navigation": spec.navigation,
            "ordering": spec.ordering,
        }
        for section, policy in sections.items():
            if policy:
                description[section] = policy.model_dump(
                    mode="json", by_alias=policy is spec.ordering
                )
        description["target_public"] = self.target_public
        if spec.imports:
            description["imports"] = spec.imports.model_dump(mode="json")
        if spec.min_imports_to_bundle is not None:
            description["min_imports_to_bundle"] = spec.min_imports_to_bundle
        if spec.min_importers_to_export is not None:
            description["min_importers_to_export"] = spec.min_importers_to_export
            description["count_tests"] = spec.count_tests
        return description | self._options()

    def _options(self) -> JsonObject:
        options: JsonObject = {}
        for key in (
            "module_docstrings",
            "discriminator_name",
            "discriminator_position",
            "module_logger_name",
            "comments",
            "docstrings",
            "docstring_readers",
            "attribute_docstring_readers",
            "future_annotations",
            "reexports",
            "private_modules",
            "public_attribute_boundary",
            "private_attribute_boundary",
            "max_positional_parameters",
            "max_module_imports",
            "max_module_name_parts",
            "module_import_exemptions",
            "max_boolean_terms",
            "max_boolean_nesting",
            "max_branch_statements",
            "max_comprehension_loops",
            "max_constructor_decisions",
            "max_private_definitions",
            "str_enum_values",
            "dataclass_options",
            "bases",
            "third_party_reexports",
        ):
            if (value := getattr(self.contract.spec, key)) is not None:
                options[key] = list(value) if isinstance(value, tuple) else value
        return options


class ContractIndex:
    def __init__(self, files: FileIndex) -> None:
        self.files = files
        self._known = frozenset(files.sources) | frozenset(files.packages)
        self.resolved = tuple(_resolved_contracts(files))
        self.project = _project_policy(files.config.structure)

    def option_briefs(
        self, module: str | None, options: tuple[PolicyOption, ...]
    ) -> dict[str, OptionBrief]:
        if module is None:
            return {}
        briefs: dict[str, OptionBrief] = {}
        for option in options:
            contract = self.policy_for(module, option)
            if contract is not None:
                briefs[option] = OptionBrief(
                    contract.name,
                    contract.package or None,
                    getattr(contract.spec, option),
                )
        return briefs

    def import_style(self, module: str | None) -> PolicyBrief[ImportStyleConfig] | None:
        contract = self.policy_for(module, "imports") if module else None
        if contract is None or contract.spec.imports is None:
            return None
        return PolicyBrief(
            contract.name, contract.package or None, contract.spec.imports
        )

    def ordering(self, module: str | None) -> PolicyBrief[OrderingConfig] | None:
        contract = self.policy_for(module, "ordering") if module else None
        if contract is None or contract.spec.ordering is None:
            return None
        return PolicyBrief(
            contract.name, contract.package or None, contract.spec.ordering
        )

    def type_dispatch(
        self, module: str | None
    ) -> PolicyBrief[TypeDispatchConfig] | None:
        contract = self.policy_for(module, "type_dispatch") if module else None
        if contract is None or contract.spec.type_dispatch is None:
            return None
        return PolicyBrief(
            contract.name, contract.package or None, contract.spec.type_dispatch
        )

    def policy_for(
        self,
        module: str,
        policy: PolicyOption,
    ) -> ResolvedContract | None:
        closest = max(
            (
                contract
                for contract in self.resolved
                if getattr(contract.spec, policy) is not None
                and is_within(module, contract.package)
            ),
            key=lambda contract: (
                len(contract.package),
                contract.spec.style_override,
                contract.priority,
            ),
            default=None,
        )
        if closest is None and getattr(self.project.spec, policy) is not None:
            return self.project
        return closest

    def describe(self, module: str | None = None) -> list[ContractBrief]:
        relevant = [
            contract
            for contract in self.resolved
            if module is None or _related(module, contract.package)
        ]
        return [
            ContractBrief(
                contract,
                missing=self._missing(contract),
                missing_public=self._missing_public(contract),
                module=module,
            )
            for contract in relevant
        ]

    def _missing(self, contract: ResolvedContract) -> tuple[str, ...]:
        return tuple(
            contract.qualify(entry)
            for entry in contract.spec.required
            if contract.qualify(entry) not in self._known
        )

    def _missing_public(self, contract: ResolvedContract) -> tuple[str, ...]:
        return tuple(
            pattern
            for pattern in contract.public or ()
            if not any(module_matches(pattern, module) for module in self._known)
        )


def _resolved_contracts(files: FileIndex) -> Iterator[ResolvedContract]:
    packages = sorted(files.packages)
    for name, spec in sorted(files.config.structure.contracts.items()):
        for package in packages:
            if module_matches(spec.match, package):
                yield ResolvedContract(name, package, spec)


def _project_policy(structure: StructureConfig) -> ResolvedContract:
    options = {name: getattr(structure, name) for name in POLICY_OPTIONS}
    spec = PackageContract.model_construct(
        match="*", reasons=structure.reasons, **options
    ).with_style_location(_PROJECT_POLICY)
    return ResolvedContract(_PROJECT_POLICY, "", spec)


def _related(module: str, package: str) -> bool:
    return is_within(module, package) or is_within(package, module)
