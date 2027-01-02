import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Literal, NamedTuple, Self, override

from pydantic import (
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from .input_model import FrozenInputModel
from .patterns import DOTTED_NAME, check_consumers, check_dotted, escapes_root

type Policy = Literal["allow", "deny"]
type TypeCheckingEdges = Literal["include", "ignore"]
type LayerAccess = Literal["exact", "inherited"]
type Libraries = Literal["any"] | tuple[str, ...]

EVERYWHERE = "everywhere"

_LAYER_PAIR = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*->\s*([A-Za-z_][\w.]*)\s*$")
_FEATURE_LAYER = re.compile(r"^([A-Za-z_]\w*)\.([A-Za-z_]\w*)$")


class FeaturesConfig(FrozenInputModel):
    root: str | None = Field(
        default=None,
        description="Package whose direct child packages are the features.",
    )
    pattern: str | None = Field(
        default=None,
        description='Dotted pattern ending in {feature}, e.g. "app.{feature}".',
    )
    include_modules: bool = Field(
        default=False,
        description="Also treat the direct child modules of the features package as features, beside its child packages.",
    )

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        if (self.root is None) == (self.pattern is None):
            msg = "set exactly one of `root` or `pattern`"
            raise ValueError(msg)
        if self.root is not None:
            check_dotted([self.root])
        if self.pattern is not None:
            segments = self.pattern.split(".")
            if segments.count("{feature}") != 1 or segments[-1] != "{feature}":
                msg = (
                    f'pattern "{self.pattern}" must end with a "{{feature}}" segment, '
                    'e.g. "gateway.{feature}"'
                )
                raise ValueError(msg)
            if len(segments) < 2:  # noqa: PLR2004 -- The feature placeholder needs a parent package.
                msg = "pattern needs a package before {feature}"
                raise ValueError(msg)
            check_dotted(segments[:-1])
        return self


type LayerName = str


class LayerConfig(FrozenInputModel):
    path: str | None = Field(
        default=None,
        description="Dotted layer path relative to a feature or root package.",
    )
    modules: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Qualified module names or package prefixes outside the feature grid assigned to this layer.",
    )
    may_depend_on: tuple[str, ...] = Field(
        default_factory=tuple, description="Layers this layer may import."
    )

    @field_validator("path")
    @classmethod
    def _path_is_dotted(cls, value: str | None) -> str | None:
        if value is not None and value != ".":
            check_dotted([value])
        return value

    @field_validator("modules")
    @classmethod
    def _modules_are_dotted(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return check_dotted(values)


class FeatureLayerEdge(NamedTuple):
    source_feature: str
    source_layer: str
    target_feature: str
    target_layer: str


class CrossFeatureAllowance(FrozenInputModel):
    source: str = Field(alias="from")
    target: str = Field(alias="to")

    @override
    def __str__(self) -> str:
        return f"{self.source} -> {self.target}"

    @model_validator(mode="after")
    def _feature_layers(self) -> Self:
        for value in (self.source, self.target):
            if not _FEATURE_LAYER.fullmatch(value):
                msg = f'"{value}" must look like "feature.layer"'
                raise ValueError(msg)
        return self

    def components(self) -> FeatureLayerEdge:
        source_feature, source_layer = self.source.split(".")
        target_feature, target_layer = self.target.split(".")
        return FeatureLayerEdge(
            source_feature, source_layer, target_feature, target_layer
        )


class CrossFeatureConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={"description": "Imports between features."}
    )

    default: Policy = Field(
        default="deny", description="Whether features may import each other at all."
    )
    allow: tuple[str | CrossFeatureAllowance, ...] = Field(
        default_factory=tuple,
        description='Allowed imports: "layer -> layer" for all features, or {from: feature.layer, to: feature.layer}.',
    )
    dependencies: Mapping[str, tuple[str, ...]] = Field(
        default_factory=dict,
        description="The other features each feature may import. Each import also needs a layer the target lists in `exposes`. Use instead of `allow`.",
    )
    exposes: Mapping[str, tuple[str, ...]] = Field(
        default_factory=dict,
        description="The layers each feature offers to the features that depend on it. `layers` still decides which importing layer may use them.",
    )

    @field_validator("allow")
    @classmethod
    def _pairs_are_well_formed(
        cls, values: tuple[str | CrossFeatureAllowance, ...]
    ) -> tuple[str | CrossFeatureAllowance, ...]:
        for value in values:
            if isinstance(value, str) and not _LAYER_PAIR.match(value):
                msg = f'"{value}" must look like "layer -> layer"'
                raise ValueError(msg)
        return values

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        if not self.dependencies and not self.exposes:
            return self
        if self.allow:
            msg = "set either `allow` or `dependencies` with `exposes`"
            raise ValueError(msg)
        if self.default == "allow":
            msg = "`dependencies` and `exposes` are only valid with `default: deny`"
            raise ValueError(msg)
        return self

    def labels(self) -> list[str]:
        labels = [str(value) for value in self.allow]
        for source, targets in self.dependencies.items():
            labels += [f"{source} -> {name} ({self._offer(name)})" for name in targets]
        return labels

    def to_json(self) -> dict[str, object]:
        return {
            "default": self.default,
            "allow": self.entries(),
            "dependencies": {name: list(v) for name, v in self.dependencies.items()},
            "exposes": {name: list(v) for name, v in self.exposes.items()},
        }

    def entries(self) -> list[dict[str, str | None]]:
        found: list[dict[str, str | None]] = []
        for value in self.allow:
            if isinstance(value, CrossFeatureAllowance):
                found.append(value.components()._asdict())
            elif match := _LAYER_PAIR.match(value):
                found.append(
                    {
                        "source_feature": None,
                        "source_layer": match.group(1),
                        "target_feature": None,
                        "target_layer": match.group(2),
                    }
                )
        return found

    def _offer(self, feature: str) -> str:
        return ", ".join(self.exposes.get(feature, ())) or "exposes nothing"


type CycleScope = Literal["features", "layers", "siblings", "modules"]


def _all_cycle_scopes() -> tuple[CycleScope, ...]:
    return ("features", "layers", "siblings")


class ImportsConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={"description": "Which imports the dependency rules look at."}
    )

    type_checking: TypeCheckingEdges = Field(
        default="include",
        description="Whether imports under `if TYPE_CHECKING:` count.",
    )
    transitive: bool = Field(
        default=False,
        description="Also check indirect layer, feature, shared, composition-root and third-party dependencies through all reachable project modules. Reports a shortest import chain; external packages are leaves.",
    )
    cycles: tuple[CycleScope, ...] = Field(
        default_factory=_all_cycle_scopes,
        description="Where architecture/import-cycle looks for cycles. Naming a scope enables the rule.",
    )
    type_checking_cycles: TypeCheckingEdges = Field(
        default="include",
        description="include follows the global type_checking setting; ignore excludes TYPE_CHECKING edges from cycle graphs only, retaining their configured treatment in other boundary checks. The modules scope checks concrete modules; existing scopes aggregate architecture nodes.",
    )

    @property
    def declares_cycles(self) -> bool:
        return "cycles" in self.model_fields_set and bool(self.cycles)


def _member_pattern(value: str) -> str:
    pattern = value.strip().replace("\\", "/")
    if not pattern or escapes_root(pattern):
        raise ValueError(
            "member globs must be nonempty workspace-relative paths without '..'"
        )
    return posixpath.normpath(pattern)


class MemberBoundaryConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Allowed target members for each matching source member."
        }
    )

    may_depend_on: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Workspace-relative member globs this member may import; [] forbids imports of other members. Overlapping source entries combine their allowances.",
    )

    @field_validator("may_depend_on")
    @classmethod
    def _member_globs(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(_member_pattern(value) for value in values))


def is_module_pattern(value: str) -> bool:
    return all(
        segment == "*" or DOTTED_NAME.fullmatch(segment) is not None
        for segment in value.split(".")
    )


class PackageTarget(FrozenInputModel):
    match: str = Field(
        description="Dotted package pattern; a whole-segment * matches one package segment."
    )

    @field_validator("match")
    @classmethod
    def _package_pattern(cls, value: str) -> str:
        if not is_module_pattern(value):
            raise ValueError(
                "must be a dotted package pattern with whole-segment * wildcards"
            )
        return value


class PublicSymbols(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Names that callers outside the analyzed code use."
        }
    )

    names: tuple[str, ...] = Field(
        min_length=1,
        description="Names relative to the package: module.symbol, module.Class.member, or a name the package initializer defines.",
    )
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = (
        Field(description="Who uses these names outside the analyzed code.")
    )

    @field_validator("names")
    @classmethod
    def _names(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(check_dotted(values)))


class PackageBoundary(PackageTarget):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Public package entry points, required modules and facade thresholds."
        }
    )

    required: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Relative dotted modules or packages that must exist in every matching package (api/missing-required-module).",
    )
    public: tuple[str, ...] | None = Field(
        default=None,
        description="Relative public module patterns (api/forbidden-module-import). '.' exposes the package facade; * matches one segment, ** any depth. Omitted: no interface restriction; []: private package. Each pattern must match analyzed code.",
    )
    public_by_consumer: Mapping[str, tuple[str, ...]] = Field(
        default_factory=dict,
        description="Importing modules mapped to a subset of exact public entry points. A name such as app.orders covers the module and everything below it; app.orders.** means the same. Every matching restriction applies.",
    )
    symbols: Mapping[str, Mapping[str, tuple[str, ...]]] = Field(
        default_factory=dict,
        description="Exact public entry point to importing module and allowed exported names (api/forbidden-symbol-import). A name such as app.orders covers the module and everything below it; app.orders.** means the same.",
    )
    min_imports_to_bundle: int | None = Field(
        default=None,
        ge=2,
        description="Suggest a package facade when one outside source module imports this many distinct paths within the package, counting a mixed facade/implementation import too (api/excess-package-import-paths). Includes proposed exports and runtime cycle evidence; no automatic rewrite.",
    )
    min_importers_to_export: int | None = Field(
        default=None,
        ge=2,
        description="Review a missing facade export when this many distinct outside modules import a public implementation name (api/missing-facade-export). Counts runtime source imports by default; no automatic API changes.",
    )
    count_tests: bool = Field(
        default=False,
        description="Include discovered test files in min_importers_to_export counts. Requires min_importers_to_export; TYPE_CHECKING-only imports never count.",
    )
    test_access: Literal["public", "mirrored"] = Field(
        default="public",
        description="How discovered tests may import this package (api/forbidden-module-import, api/excess-package-import-paths). public: through its public entry points, like any outside caller. mirrored: a test whose tests.mirror path mirrors a module inside the package counts as inside it; conftest.py and other tests stay outside callers.",
    )
    public_symbols: tuple[PublicSymbols, ...] = Field(
        default_factory=tuple,
        description="Symbols that are public by design although no analyzed module outside their own uses them, such as test helpers for other repositories (visibility/prefer-private-symbol, complexity/unused-definition). Other rules still check them. A complete check reports names no analyzed module defines.",
    )

    def declares_policy(self) -> bool:
        entry_points = bool(self.required) or self.public is not None
        facade_checks = (
            self.min_imports_to_bundle is not None
            or self.min_importers_to_export is not None
        )
        return entry_points or facade_checks or bool(self.public_symbols)

    @field_validator("required")
    @classmethod
    def _required_modules(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(check_dotted(values)))

    @field_validator("public")
    @classmethod
    def _public_modules(cls, values: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if values is None:
            return None
        for value in values:
            if value == ".":
                continue
            if any(
                segment not in ("*", "**") and not DOTTED_NAME.fullmatch(segment)
                for segment in value.split(".")
            ):
                raise ValueError(
                    "public entries must be relative dotted module patterns or '.'"
                )
        return tuple(dict.fromkeys(values))

    @model_validator(mode="after")
    def _consumer_entries(self) -> Self:
        if self.public_by_consumer and self.public is None:
            raise ValueError("public_by_consumer requires public")
        for consumer, entries in self.public_by_consumer.items():
            check_consumers([consumer])
            if any(
                "*" in entry or entry not in (self.public or ()) for entry in entries
            ):
                raise ValueError("public_by_consumer requires exact entries in public")
        return self

    @model_validator(mode="after")
    def _symbol_contracts(self) -> Self:
        for entry, consumers in self.symbols.items():
            if entry not in (self.public or ()) or "*" in entry:
                raise ValueError("symbols requires an exact entry in public")
            check_consumers(consumers)
            for names in consumers.values():
                if any(
                    "." in name or not DOTTED_NAME.fullmatch(name) for name in names
                ):
                    raise ValueError("symbols requires simple exported names")
        return self

    @model_validator(mode="after")
    def _has_export_threshold(self) -> Self:
        if self.count_tests and self.min_importers_to_export is None:
            raise ValueError("count_tests requires min_importers_to_export")
        return self


@dataclass(frozen=True, slots=True)
class LayerBinding:
    prefix: str
    layer: str
    key: str


class OptionalImports(FrozenInputModel):
    entries: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Local modules to keep importable without this extra, in addition to architecture.optional_import_entries.",
    )
    imports: tuple[str, ...] = Field(
        min_length=1, description="Explicit Python import roots supplied by the extra."
    )

    @field_validator("entries", "imports")
    @classmethod
    def _modules(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(check_dotted(values)))


class ArchitectureConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Features, layers and the modules around them."
        }
    )

    features: FeaturesConfig | None = Field(
        default=None, description="Where the features (vertical slices) live."
    )
    shared: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Modules every feature may import; they must not import features.",
    )
    composition_root: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Modules that wire everything; nothing may import them.",
    )
    wiring: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Provider modules (whole-segment * allowed) that may import across layers and features; they keep their feature and layer.",
    )
    layers: Mapping[LayerName, LayerConfig] = Field(
        default_factory=dict, description="The layers and what each may import."
    )
    layer_access: LayerAccess = Field(
        default="exact",
        description="What an entry in `layers` permits. exact: only the listed layer. inherited: also every layer that one may import, which needs lists without a cycle. Third-party permissions are never inherited.",
    )
    cross_feature: CrossFeatureConfig = Field(
        default_factory=CrossFeatureConfig, description="Imports between features."
    )
    optional_import_entries: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Local modules every extra in optional_imports must keep importable; each extra adds its own entries.",
    )
    optional_imports: Mapping[str, OptionalImports] = Field(
        default_factory=dict,
        description="Optional extras and the entry modules that must not load them eagerly (architecture/eager-optional-import).",
    )
    layer_root: str | None = Field(
        default=None,
        description="Package whose child named like a layer belongs to that layer. Defaults to the package that holds features.root.",
    )
    third_party: Mapping[str, Libraries] | None = Field(
        default=None,
        description="Which libraries `everywhere`, a layer or a dotted module may import. A layer may import only what is listed for it; a library listed for a module is reserved for that module, the modules below it and layers that list it too. `any` opens a layer. Omitted: no restriction.",
    )
    import_graph: ImportsConfig = Field(
        default_factory=ImportsConfig,
        description="Which imports count in the architecture graph.",
    )
    members: Mapping[str, MemberBoundaryConfig] = Field(
        default_factory=dict,
        description="Root-only uv workspace boundaries: source member path glob -> {may_depend_on: [target member globs]}. Unmatched source members are unrestricted; '.' names the root project. architecture/member-boundary checks direct imports.",
    )

    packages: Mapping[str, PackageBoundary] = Field(
        default_factory=dict,
        description="Public interfaces and required modules for matching packages.",
    )
    canonical_exports: Mapping[str, str] = Field(
        default_factory=dict,
        description="Definition or alias to its canonical public export.",
    )

    @property
    def has_layout(self) -> bool:
        return bool(
            self.model_fields_set
            - {
                "packages",
                "canonical_exports",
                "optional_import_entries",
                "optional_imports",
                "import_graph",
                "layer_access",
                "layer_root",
                "members",
                "third_party",
            }
        )

    @property
    def has_module_bindings(self) -> bool:
        return bool(self.module_bindings() or self.default_bindings())

    def module_bindings(self) -> list[LayerBinding]:
        bindings: list[LayerBinding] = []
        for layer, spec in self.layers.items():
            bindings.extend(
                LayerBinding(prefix, layer, f"layer_modules.{layer}[{index}]")
                for index, prefix in enumerate(spec.modules)
            )
        return bindings

    def default_bindings(self) -> list[LayerBinding]:
        features_root = self.features.root if self.features else None
        package = self.layer_root or (features_root or "").rpartition(".")[0]
        if not package:
            return []
        bindings = [
            LayerBinding(f"{package}.{layer}", layer, f"layers.{layer}")
            for layer in self.layers
        ]
        return [binding for binding in bindings if binding.prefix != features_root]

    def required_bindings(self) -> list[LayerBinding]:
        unplaced = {
            name
            for name, layer in self.layers.items()
            if layer.path is None and not layer.modules
        }
        defaults = [
            binding for binding in self.default_bindings() if binding.layer in unplaced
        ]
        return [*self.module_bindings(), *defaults]

    def inherited_layers(self, layer: LayerName) -> dict[LayerName, LayerName]:
        if self.layer_access == "exact":
            return {}
        listed = self.layers[layer].may_depend_on
        granted_by: dict[LayerName, LayerName] = {}
        for entry in listed:
            reached = [entry]
            for current in reached:
                for name in self.layers[current].may_depend_on:
                    if name != layer and name not in listed and name not in granted_by:
                        granted_by[name] = entry
                        reached.append(name)
        return granted_by

    def libraries_of(self, layer: LayerName) -> tuple[str, ...] | None:
        if self.third_party is None or self.third_party.get(layer) == "any":
            return None
        everywhere = self.third_party.get(EVERYWHERE, ())
        own = self.third_party.get(layer, ())
        return tuple(dict.fromkeys([*everywhere, *own]))

    def module_libraries(self) -> list[tuple[str, tuple[str, ...]]]:
        return [
            (key, tuple(libraries))
            for key, libraries in (self.third_party or {}).items()
            if key != EVERYWHERE and key not in self.layers
        ]

    def optional_entries(self, extra: str) -> list[str]:
        policy = self.optional_imports[extra]
        return list(dict.fromkeys([*self.optional_import_entries, *policy.entries]))

    @field_validator("optional_import_entries")
    @classmethod
    def _optional_entries(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(check_dotted(values)))

    @model_validator(mode="after")
    def _extras_have_entries(self) -> Self:
        if not self.optional_import_entries:
            for extra, policy in self.optional_imports.items():
                if not policy.entries:
                    raise ValueError(
                        f"optional_imports.{extra} needs entries or optional_import_entries"
                    )
        return self

    @field_validator("canonical_exports")
    @classmethod
    def _canonical_names(cls, values: Mapping[str, str]) -> Mapping[str, str]:
        names = [*values, *values.values()]
        check_dotted(names)
        if any("." not in name for name in names):
            raise ValueError("canonical exports require qualified module.symbol names")
        return values

    @field_validator("members")
    @classmethod
    def _member_patterns(
        cls, values: Mapping[str, MemberBoundaryConfig]
    ) -> Mapping[str, MemberBoundaryConfig]:
        result: dict[str, MemberBoundaryConfig] = {}
        for key, policy in values.items():
            pattern = _member_pattern(key)
            if pattern in result:
                raise ValueError(f'duplicate member glob "{pattern}"')
            result[pattern] = policy
        return result

    @field_validator("shared", "composition_root")
    @classmethod
    def _modules_are_dotted(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return check_dotted(values)

    @field_validator("wiring")
    @classmethod
    def _wiring_patterns(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            if not is_module_pattern(value):
                msg = f'"{value}" must be a dotted module pattern with whole-segment * wildcards'
                raise ValueError(msg)
        return values
