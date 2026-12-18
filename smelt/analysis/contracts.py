"""Resolve package contracts against the analyzed inventory, without importing code."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from smelt.config.models import POLICY_DEFAULTS, POLICY_OPTIONS, PackageContract
from smelt.config.patterns import module_matches
from smelt.model import is_within

if TYPE_CHECKING:
    from smelt.analysis.files import FileIndex
    from smelt.config.models import PublicAttributeBoundary, StructureConfig

_PROJECT_POLICY = "style"

type PolicyOption = Literal[
    "imports",
    "reexports",
    "module_docstrings",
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
    "module_import_exemptions",
    "max_comprehension_loops",
    "max_constructor_decisions",
    "max_constructor_parameters",
    "anonymous_dict_min_keys",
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
        """Closest package first, then more literal segments and later v4 entries."""
        order = self.spec.override_order
        specificity = -self.spec.match.count("*") if order else 0
        return OverridePriority(len(self.package), specificity, order)

    @property
    def project_wide(self) -> bool:
        """Whether this is the structure-level policy rather than a package contract."""
        return not self.package

    @property
    def origin(self) -> str:
        """How findings name the policy: structure or contract "<name>"."""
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


class ContractIndex:
    def __init__(self, files: FileIndex) -> None:
        self.files = files
        self._known = frozenset(files.sources) | frozenset(files.packages)
        self.resolved = tuple(
            ResolvedContract(name, package, spec)
            for name, spec in sorted(files.config.structure.contracts.items())
            for package in sorted(files.packages)
            if module_matches(spec.match, package)
        )
        self.project = _project_policy(files.config.structure)

    def header_brief(self, module: str | None) -> dict[str, Any]:
        policies: dict[str, Any] = {}
        if module is None:
            return policies
        for key in ("module_docstrings", "future_annotations"):
            contract = self.policy_for(module, key)
            if contract is not None:
                policies[key] = {
                    "contract": contract.name,
                    "package": contract.package or None,
                    "policy": getattr(contract.spec, key),
                }
        return policies

    def naming_brief(self, module: str | None) -> dict[str, Any]:
        contract = self.policy_for(module, "private_modules") if module else None
        if contract is None:
            return {}
        return {
            "private_modules": {
                "contract": contract.name,
                "package": contract.package or None,
                "policy": contract.spec.private_modules,
            }
        }

    def style_brief(self, module: str | None) -> dict[str, Any] | None:
        contract = self.style_for(module) if module else None
        if contract is None or contract.spec.imports is None:
            return None
        return {
            "contract": contract.name,
            "package": contract.package or None,
            **contract.spec.imports.model_dump(mode="json"),
        }

    def style_for(self, module: str) -> ResolvedContract | None:
        return self.policy_for(module, "imports")

    def ordering_brief(self, module: str | None) -> dict[str, Any] | None:
        contract = self.policy_for(module, "ordering") if module else None
        if contract is None or contract.spec.ordering is None:
            return None
        return {
            "contract": contract.name,
            "package": contract.package or None,
            **contract.spec.ordering.model_dump(mode="json", by_alias=True),
        }

    def dispatch_brief(self, module: str | None) -> dict[str, Any] | None:
        contract = self.policy_for(module, "type_dispatch") if module else None
        if contract is None or contract.spec.type_dispatch is None:
            return None
        return {
            "contract": contract.name,
            "package": contract.package or None,
            **contract.spec.type_dispatch.model_dump(mode="json"),
        }

    def threshold(
        self,
        module: str,
        policy: Literal[
            "max_module_imports",
            "max_positional_parameters",
            "max_comprehension_loops",
            "max_constructor_decisions",
            "max_constructor_parameters",
            "anonymous_dict_min_keys",
            "max_private_definitions",
        ],
    ) -> tuple[int, ResolvedContract | None]:
        """The effective limit and where it is set; None means the built-in default."""
        contract = self.policy_for(module, policy)
        value: int | None = getattr(contract.spec, policy) if contract else None
        if value is None:
            return int(getattr(POLICY_DEFAULTS, policy)), None
        return value, contract

    def public_attribute_boundary(self, module: str) -> PublicAttributeBoundary:
        contract = self.policy_for(module, "public_attribute_boundary")
        boundary = contract.spec.public_attribute_boundary if contract else None
        return boundary or POLICY_DEFAULTS.public_attribute_boundary

    def policy_for(
        self,
        module: str,
        policy: PolicyOption,
    ) -> ResolvedContract | None:
        """The closest contract setting policy, else structure when it sets it."""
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

    def describe(self, module: str | None = None) -> list[dict[str, Any]]:
        """Contracts containing a target, or below a package/project target."""
        return [
            describe_contract(
                contract,
                missing=self._missing(contract),
                missing_public=self._missing_public(contract),
                module=module,
            )
            for contract in self.resolved
            if module is None
            or is_within(module, contract.package)
            or is_within(contract.package, module)
        ]

    def _missing(self, contract: ResolvedContract) -> list[str]:
        return [
            contract.qualify(entry)
            for entry in contract.spec.required
            if contract.qualify(entry) not in self._known
        ]

    def _missing_public(self, contract: ResolvedContract) -> list[str]:
        return [
            pattern
            for pattern in contract.public or ()
            if not any(module_matches(pattern, module) for module in self._known)
        ]


def describe_contract(
    contract: ResolvedContract,
    *,
    missing: list[str],
    missing_public: list[str],
    module: str | None = None,
) -> dict[str, Any]:
    """A resolved contract's policy and the required and public modules it lacks."""
    spec = contract.spec
    description: dict[str, Any] = {
        "name": contract.name,
        "package": contract.package,
        "match": spec.match,
        "rules": spec.model_dump(mode="json", include={"rules"})["rules"],
        "required": [contract.qualify(entry) for entry in spec.required],
        "missing": missing,
        "public": list(contract.public) if contract.public is not None else None,
        "missing_public": missing_public,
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
    if spec.type_dispatch:
        description["type_dispatch"] = spec.type_dispatch.model_dump(mode="json")
    if spec.errors:
        description["errors"] = spec.errors.model_dump(mode="json")
    if spec.navigation:
        description["navigation"] = spec.navigation.model_dump(mode="json")
    if spec.ordering:
        description["ordering"] = spec.ordering.model_dump(mode="json", by_alias=True)
    description["target_public"] = (
        contract.exposes(module)
        if module
        and is_within(module, contract.package)
        and contract.public is not None
        else None
    )
    if spec.imports:
        description["imports"] = spec.imports.model_dump(mode="json")
    if spec.min_imports_to_bundle is not None:
        description["min_imports_to_bundle"] = spec.min_imports_to_bundle
    if spec.min_importers_to_export is not None:
        description["min_importers_to_export"] = spec.min_importers_to_export
        description["count_tests"] = spec.count_tests
    for key in (
        "module_docstrings",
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
        "module_import_exemptions",
        "max_comprehension_loops",
        "max_constructor_decisions",
        "max_private_definitions",
        "str_enum_values",
        "dataclass_options",
        "bases",
        "third_party_reexports",
    ):
        if (value := getattr(spec, key)) is not None:
            description[key] = value
    return description


def _project_policy(structure: StructureConfig) -> ResolvedContract:
    """structure-level options as a contract that every package inherits."""
    options = {name: getattr(structure, name) for name in POLICY_OPTIONS}
    spec = PackageContract.model_construct(
        match="*", reasons=structure.reasons, **options
    ).with_style_location(_PROJECT_POLICY)
    return ResolvedContract(_PROJECT_POLICY, "", spec)
