import builtins
import keyword
import posixpath
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal, NamedTuple, Self

from pydantic import (
    ConfigDict,
    Field,
    PrivateAttr,
    SerializerFunctionWrapHandler,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import SchemaError

from .architecture import (
    ArchitectureConfig,
    PackageBoundary,
    PackageTarget,
)
from .input_model import FrozenInputModel
from .patterns import DOTTED_NAME, check_dotted, document_glob, escapes_root

type ConfigVersion = Literal[5, 6]
type RuleSwitch = Literal["on", "off"]
type ModuleImportExemption = Literal["facades", "composition_root", "wiring"]
type PublicAttributeBoundary = Literal["class", "module"]
type PrivateAttributeBoundary = Literal["module", "package"]
type ReexportStyle = Literal["all", "alias", "allow"]
type Permission = Literal["allow", "forbid"]
type StrEnumValueStyle = Literal["auto", "explicit"]

ALL_RULES = "ALL"
_RULE_CODE = re.compile(r"^[A-Z]+[0-9]+$")
_RULE_NAME = re.compile(
    r"^[a-z][a-z0-9]*(-[a-z0-9]+)*(/([a-z][a-z0-9]*(-[a-z0-9]+)*)?)?$"
)


def _check_pattern(value: str) -> None:
    if not value.strip():
        raise ValueError("reason_pattern must not be empty")
    try:
        TypeAdapter(Annotated[str, StringConstraints(pattern=value)])
    except SchemaError:
        msg = f'reason_pattern "{value}" is not a valid regular expression'
        raise ValueError(msg) from None


class RepeatedCleanup(FrozenInputModel):
    min_tests: int = Field(
        default=3,
        ge=2,
        description="Minimum tests in a module with the same construction and cleanup calls.",
    )


class RuleOverride(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Rule state, parameters and the reason for an exception."
        }
    )

    state: RuleSwitch | None = Field(
        default=None,
        description="Turn this rule on or off. Omit state to refine inherited parameters without changing activation.",
    )
    min_keys: int | None = Field(default=None, ge=2)
    min_items: int | None = Field(default=None, ge=2)
    reason_pattern: str | None = None
    min_modules: int | None = Field(default=None, ge=2)
    repeated_cleanup: RepeatedCleanup | None = None
    polling_loops: bool | None = None
    expected_values: bool | None = None
    max_string_length: int | None = Field(default=None, ge=1)
    exception_loops: bool | None = None
    tests: Permission | None = Field(
        default=None,
        description="allow leaves the files under project.test_roots out of this rule; forbid, the default, checks them too.",
    )
    max: int | None = Field(
        default=None,
        ge=0,
        description="The rule's limit, for rules that count something, e.g. complexity/excess-positional-parameters. Package and member entries refine the root limit for their files.",
    )
    reason: str | None = Field(default=None, min_length=1)

    @field_validator("reason_pattern")
    @classmethod
    def _valid_pattern(cls, value: str | None) -> str | None:
        if value is not None:
            _check_pattern(value)
        return value

    @field_validator("reason")
    @classmethod
    def _reason_is_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("reason must not be blank")
        return None if value is None else value.strip()

    @model_validator(mode="after")
    def _sets_something(self) -> Self:
        if any(
            value is not None
            for value in (
                self.min_keys,
                self.min_items,
                self.reason_pattern,
                self.min_modules,
                self.repeated_cleanup,
                self.polling_loops,
                self.expected_values,
                self.max_string_length,
                self.exception_loops,
                self.tests,
            )
        ):
            return self
        if self.max is None and self.state is None:
            raise ValueError("a rule entry must set a state or a rule parameter")
        if self.max is None and self.reason is None:
            raise ValueError(
                "reason is required when the entry sets only a state; write the state directly otherwise"
            )
        return self


type RuleSetting = RuleSwitch | RuleOverride
UNCOVERED_SOURCE = "architecture/uncovered-source"
LIMIT_RULES = {
    "max_module_imports": "complexity/excess-module-imports",
    "max_module_name_parts": "layout/excess-module-name-parts",
    "max_positional_parameters": "complexity/excess-positional-parameters",
    "max_boolean_terms": "complexity/excess-boolean-terms",
    "max_boolean_nesting": "complexity/excess-boolean-nesting",
    "max_branch_statements": "complexity/excess-branch-statements",
    "max_comprehension_loops": "complexity/excess-comprehension-steps",
    "max_constructor_decisions": "complexity/excess-constructor-decisions",
    "max_private_definitions": "complexity/excess-private-definitions",
    "max_constructor_parameters": "complexity/excess-constructor-parameters",
    "max_patches_per_test": "tests/excess-patches",
    "max_uncovered_facade_callers": "meta/uncovered-package-facade",
    "max_instruction_words": "docs/excess-instruction-words",
}
type _PolicyReason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]


class SourceExclusion(FrozenInputModel):
    path: str = Field(
        description="Project-relative glob of source files deliberately excluded from analysis."
    )
    reason: str = Field(
        description="Why this code is outside this architecture policy."
    )

    @field_validator("path", "reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value.strip()


class ProjectConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={"description": "Which packages and tests smelt reads."}
    )

    root_packages: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Top-level packages to check; discovered from source_roots when omitted.",
    )
    source_roots: tuple[str, ...] = Field(
        default_factory=lambda: (".",),
        description="Directories that contain the root packages, e.g. [src].",
    )
    test_roots: tuple[str, ...] = Field(
        default_factory=lambda: ("tests",),
        description="Directories with the tests; with layout: mirror they must exist.",
    )
    exclude: tuple[str | SourceExclusion, ...] = Field(
        default_factory=tuple,
        description="Path globs or {path, reason} entries smelt skips entirely. architecture/uncovered-source requires a reason for every exclusion.",
    )
    forbidden_directories: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Directory names the project does not allow at any depth (layout/forbidden-directory).",
    )
    public_api: Mapping[str, _PolicyReason] = Field(
        default_factory=dict,
        description="Modules and names that callers outside the analyzed code use, each with that caller as its reason (visibility/prefer-private-symbol, complexity/unused-definition). A module keeps the public names it defines and a class its public members; module.symbol keeps one name. Private names and submodules stay checked, and so do other rules. A complete check reports an entry no analyzed module defines.",
    )
    workspace: Literal["uv"] | None = Field(
        default=None,
        description="uv: read members from tool.uv.workspace in pyproject.toml. source_roots and test_roots then apply inside every member, root packages are discovered per member, and a member's own smelt.yml refines this policy for its files.",
    )
    workspace_layout: Literal["flat", "src"] | None = Field(
        default=None,
        description="Canonical uv workspace package layout (layout/workspace-layout-convention). Use flat for member/member or src for member/src/member.",
    )
    python_version: str | None = Field(
        default=None,
        pattern=r"^3\.[0-9]+$",
        description="Explicit minimum supported Python version for version-aware conventions, e.g. 3.14. Overrides per-project requires-python metadata; never inferred from the running interpreter or .python-version.",
    )

    @property
    def exclude_patterns(self) -> list[str]:
        return [
            entry if isinstance(entry, str) else entry.path for entry in self.exclude
        ]

    @field_validator("forbidden_directories")
    @classmethod
    def _directory_names(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for name in values:
            if (
                name.strip() != name
                or name in ("", ".", "..")
                or any(char in name for char in "/\\*?")
            ):
                msg = f'"{name}" must be the name of one directory, without a path or wildcards'
                raise ValueError(msg)
        return values

    @field_validator("public_api")
    @classmethod
    def _public_names(cls, values: Mapping[str, str]) -> Mapping[str, str]:
        check_dotted(values)
        return values

    @field_validator("source_roots", "test_roots")
    @classmethod
    def _normalize_roots(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            dict.fromkeys(posixpath.normpath(v.replace("\\", "/")) for v in values)
        )

    @field_validator("root_packages")
    @classmethod
    def _root_packages_are_top_level(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in check_dotted(values):
            if "." in value:
                msg = f'"{value}" must be a top-level package name'
                raise ValueError(msg)
        return values


class ImportStyleConfig(FrozenInputModel):
    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, raw: object) -> object:
        return {"style": raw} if isinstance(raw, str) else raw

    style: Literal["relative", "absolute"] = Field(
        default="relative",
        description="relative: prefer relative first-party imports up to max_relative_level, absolute beyond it; absolute: always use absolute imports.",
    )
    max_relative_level: int = Field(
        default=1,
        ge=1,
        description="Maximum dots in a relative import when style is relative. Cross-root and deeper imports stay absolute.",
    )


type DataclassOption = Literal["frozen", "slots", "kw_only"]


type ModuleOrderSlot = Literal[
    "docstring",
    "future-imports",
    "imports",
    "dunder-assignments",
    "type-vars",
    "public",
    "private",
    "main-guard",
]
type ClassOrderSlot = Literal[
    "class-attributes", "init", "dunders", "public", "private"
]


def _module_order() -> tuple[ModuleOrderSlot, ...]:
    return (
        "docstring",
        "future-imports",
        "imports",
        "dunder-assignments",
        "type-vars",
        "public",
        "private",
        "main-guard",
    )


def _class_order() -> tuple[ClassOrderSlot, ...]:
    return ("class-attributes", "init", "dunders", "public", "private")


class OrderingConfig(FrozenInputModel):
    module: tuple[ModuleOrderSlot, ...] = Field(default_factory=_module_order)
    class_order: tuple[ClassOrderSlot, ...] = Field(
        default_factory=_class_order, alias="class"
    )
    constants_exempt: bool = Field(
        default=False,
        description="Treat private uppercase module constants like public definitions, preserving their relative order.",
    )
    constants_first: bool = Field(
        default=False,
        description="Place uppercase module constants bound once to a literal ahead of public and private definitions, preserving their relative order. Wins over constants_exempt.",
    )
    fix: Literal["off", "safe-only"] = Field(
        default="safe-only",
        description="Permit bounded ordering fixes only when check --fix is explicitly requested. Plain check never writes source.",
    )

    @field_validator("module")
    @classmethod
    def _module_slots(
        cls, values: tuple[ModuleOrderSlot, ...]
    ) -> tuple[ModuleOrderSlot, ...]:
        if len(values) != len(set(values)) or set(values) != set(_module_order()):
            raise ValueError(
                "module order must contain every module category exactly once"
            )
        if values.index("public") > values.index("private"):
            raise ValueError("layout/definition-order requires public before private")
        if (
            values[:3] != ("docstring", "future-imports", "imports")
            or values[-1] != "main-guard"
        ):
            raise ValueError(
                "module order must start with docstring, future-imports, imports and end with main-guard"
            )
        return values

    @field_validator("class_order")
    @classmethod
    def _class_slots(
        cls, values: tuple[ClassOrderSlot, ...]
    ) -> tuple[ClassOrderSlot, ...]:
        if len(values) != len(set(values)) or set(values) != set(_class_order()):
            raise ValueError(
                "class order must contain every class category exactly once"
            )
        if values.index("public") > values.index("private"):
            raise ValueError("layout/definition-order requires public before private")
        return values


class NavigationConfig(FrozenInputModel):
    namespace_types: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Qualified classes whose instances complexity/excess-attribute-depth treats as namespaces, together with every attribute reached through them, e.g. an SDK client that groups domain APIs: [sdk.Client].",
    )
    instance_factories: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Qualified callables that return an instance of the class passed as their first positional argument, such as a typed state descriptor or a dependency marker: [framework.State]. complexity/excess-attribute-depth then types class attributes and constructor assignments made with them.",
    )

    @field_validator("namespace_types", "instance_factories")
    @classmethod
    def _qualified_names(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            if not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)+", value):
                msg = f"{value!r} is not a qualified name such as package.module.Name"
                raise ValueError(msg)
        return values


class TypeDispatchConfig(FrozenInputModel):
    style: Literal["allow", "match"] = "match"
    min_branches: int = Field(
        default=3,
        ge=2,
        description="Minimum number of type-tested if/elif branches, or adjacent guards that each return or raise, over the same simple name before idioms/prefer-match-type-dispatch suggests match/case.",
    )


class ErrorPolicy(FrozenInputModel):
    base: str | None = Field(
        default=None,
        description="Fully qualified project exception that production code raises instead of builtin exceptions (modeling/prefer-domain-exception), e.g. app.errors.AppError. Omitted: {} lifts an outer policy.",
    )
    allow: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Builtin exception names that may still be raised, in addition to NotImplementedError, StopIteration, StopAsyncIteration, GeneratorExit, KeyboardInterrupt and SystemExit, e.g. [TypeError].",
    )

    @field_validator("base")
    @classmethod
    def _base(cls, value: str | None) -> str | None:
        if value is not None and ("." not in value or not DOTTED_NAME.fullmatch(value)):
            raise ValueError(
                f"errors.base must be a fully qualified class name: {value!r}"
            )
        return value

    @field_validator("allow")
    @classmethod
    def _allow(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            if not isinstance(getattr(builtins, value, None), type) or not issubclass(
                getattr(builtins, value), BaseException
            ):
                raise ValueError(
                    f"errors.allow entries must be builtin exception names: {value!r}"
                )
        return tuple(dict.fromkeys(values))


class PackagePolicy(FrozenInputModel):
    imports: ImportStyleConfig | None = Field(
        default=None,
        description="Import style (layout/import-style-convention). Setting it enables the rule. The closest package contract overrides the project-wide style.",
    )
    reexports: ReexportStyle | None = Field(
        default=None,
        description="Package initializer re-export convention (api/reexport-convention). all uses __all__; alias uses same-name import aliases. allow permits either spelling. Selecting the rule alone uses all.",
    )
    module_import_exemptions: tuple[ModuleImportExemption, ...] | None = Field(
        default=None,
        description="complexity/excess-module-imports exemptions: facades skips all package initializers; composition_root skips declared composition roots; wiring skips architecture.wiring modules; [] checks all. Omitted means [facades, composition_root].",
    )
    module_docstrings: Literal["allow", "forbid", "require"] | None = Field(
        default=None,
        description="Module-docstring convention: require a non-empty initial docstring or forbid any initial docstring (layout/module-docstring-convention), or allow either. Includes package initializers; function and class documentation is unaffected.",
    )
    discriminator_name: str | None = Field(
        default=None,
        description="Python field name that tells the members of a union apart, such as type or kind (modeling/discriminator-name-convention). Setting it enables the rule; a package override sets another name for its package. Must be a Python identifier. Renaming stays manual.",
    )
    discriminator_position: Literal["first", "last"] | None = Field(
        default=None,
        description="Where a member of a discriminated union declares its discriminator among its own fields: first or last (modeling/misplaced-discriminator). Setting it enables the rule; a package override sets the other value for its package. Moving the field stays manual.",
    )
    module_logger_name: str | None = Field(
        default=None,
        description="Name that binds the module logger, a direct module-level assignment of logging.getLogger(__name__) (layout/module-logger-name-convention), e.g. logger or _logger. Setting it enables the rule; a package override sets another name for its package. Must be a Python identifier. Renaming stays manual.",
    )
    comments: Permission | None = Field(
        default=None,
        description="Comment convention: forbid reports every comment in production and test modules except a tool directive in its tool's syntax, a shebang or encoding line and a license header (layout/forbidden-comment); allow exempts a more specific package. Docstrings are unaffected.",
    )
    docstrings: Literal["allow", "interfaces", "forbid"] | None = Field(
        default=None,
        description="Docstring convention for classes and functions (layout/forbidden-docstring): interfaces keeps docstrings only on interfaces, a Protocol with its members and an abstract class with its abstract methods, and reports every other class and function docstring and every string statement outside a docstring position, such as attribute docstrings, in production and test modules; forbid reports the interfaces too; allow exempts a more specific package. Module docstrings belong to module_docstrings.",
    )
    docstring_readers: tuple[str, ...] | None = Field(
        default=None,
        description="Qualified decorators and base classes that read docstrings at runtime, e.g. [harnessed.tool, pydantic.BaseModel]. A function they decorate and a class derived from them keep their docstrings under docstrings: interfaces and forbid, as do the attribute docstrings of such a class unless attribute_docstring_readers is set. [] lifts an outer list.",
    )
    attribute_docstring_readers: tuple[str, ...] | None = Field(
        default=None,
        description="Qualified base classes whose subclasses keep their attribute docstrings, the strings after a field, under docstrings: interfaces and forbid, for a library that reads them at runtime. Omitted means docstring_readers. [] exempts no attribute docstrings while docstring_readers still exempts class and function docstrings, and lifts an outer list. A base listed only here does not exempt the class docstring.",
    )
    future_annotations: Literal["allow", "forbid", "when-needed"] | None = Field(
        default=None,
        description="allow: preserve; forbid: reject the annotations future import (typing/forbidden-future-annotations); when-needed: reject it for a declared Python 3.14+ minimum, otherwise conservatively suggest review when no postponement need is found (typing/redundant-future-annotations). No automatic rewriting.",
    )
    private_modules: Permission | None = Field(
        default=None,
        description="Naming convention (layout/module-name-convention): forbid module and package names starting with _, except the special __init__.py and __main__.py files. Private functions and methods are unaffected.",
    )
    forbidden_class_affixes: tuple[str, ...] | None = Field(
        default=None,
        description="Class-name prefixes and suffixes forbidden by modeling/forbidden-class-affix. Matching is case-sensitive. [] lifts the restriction. The omitted option preserves the Base convention.",
    )
    public_attribute_boundary: PublicAttributeBoundary | None = Field(
        default=None,
        description="Visibility boundary for public data attributes: class uses the owning class; module also allows other production code in the defining module. Setting it, including class, enables visibility/prefer-private-symbol. Omitted means class.",
    )
    private_attribute_boundary: PrivateAttributeBoundary | None = Field(
        default=None,
        description="Ownership boundary for private attribute access in visibility/foreign-private-access: module allows same-module cooperation; package allows modules of the same immediate Python package. Private module symbols always use the module boundary. Setting it enables the rule. Omitted means module.",
    )
    ordering: OrderingConfig | None = Field(
        default=None,
        description="Definition order for modules and classes. Dependencies and execution barriers take precedence over category priority. Configures layout/definition-order, which is enabled through rules.",
    )
    type_dispatch: TypeDispatchConfig | None = Field(
        default=None,
        description="idioms/prefer-match-type-dispatch match/case preference for same-subject isinstance chains. No automatic rewrite.",
    )
    navigation: NavigationConfig | None = Field(
        default=None,
        description="Namespace evidence for complexity/excess-attribute-depth about types Smelt cannot analyze, such as third-party SDK clients and typed descriptors. {} lifts an outer policy.",
    )
    str_enum_values: StrEnumValueStyle | None = Field(
        default=None,
        description="StrEnum value convention (modeling/str-enum-value-convention): explicit reports auto() members; auto reports explicit strings that auto() derives, except in classes with custom values. Setting it enables modeling/str-enum-value-convention. Omitted means explicit.",
    )
    dataclass_options: tuple[DataclassOption, ...] | None = Field(
        default=None,
        description="Dataclass options every production @dataclass must set to True (modeling/missing-dataclass-option): frozen, slots or kw_only. [] lifts an outer requirement. Missing slots is not reported for classes with a base from outside the project or a functools.cached_property. No automatic rewrite.",
    )
    bases: Mapping[str, str] | None = Field(
        default=None,
        description="Map a base class from outside the project to the project base that classes must inherit instead (modeling/prefer-project-base-class), e.g. {pydantic.BaseModel: app.core.Options}. Keys and values are fully qualified names. Classes in the module that defines the project base are exempt; {} lifts an outer mapping. No automatic rewrite.",
    )
    third_party_reexports: tuple[str, ...] | None = Field(
        default=None,
        description="Top-level installed import packages, e.g. [fastapi, pydantic], whose initializer re-exports api/prefer-facade-import also suggests. Smelt reads their sources from the interpreter it runs in without importing them; packages it cannot find are skipped. [] lifts an outer list.",
    )
    errors: ErrorPolicy | None = Field(
        default=None,
        description="Project exception policy (modeling/prefer-domain-exception): production code raises subclasses of base instead of builtin exceptions, except names in allow. Raises inside protocol dunder methods and pydantic validators are exempt. {} lifts an outer policy; no automatic rewrite.",
    )

    @field_validator("dataclass_options")
    @classmethod
    def _dataclass_options(
        cls, values: tuple[DataclassOption, ...] | None
    ) -> tuple[DataclassOption, ...] | None:
        return None if values is None else tuple(dict.fromkeys(values))

    @field_validator("module_logger_name", "discriminator_name")
    @classmethod
    def _field_identifier(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is not None and (not value.isidentifier() or keyword.iskeyword(value)):
            raise ValueError(
                f"{info.field_name} must be a Python identifier: {value!r}"
            )
        return value

    @field_validator("forbidden_class_affixes")
    @classmethod
    def _class_affixes(cls, values: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if values is None:
            return None
        for value in values:
            if (
                value.startswith("_")
                or "." in value
                or not DOTTED_NAME.fullmatch(value)
            ):
                raise ValueError(f"expected a class-name affix, got {value!r}")
        return tuple(dict.fromkeys(values))

    @field_validator("module_import_exemptions")
    @classmethod
    def _unique(cls, values: tuple[str, ...] | None) -> tuple[str, ...] | None:
        return None if values is None else tuple(dict.fromkeys(values))

    @field_validator("third_party_reexports")
    @classmethod
    def _third_party_reexports(
        cls, values: tuple[str, ...] | None
    ) -> tuple[str, ...] | None:
        if values is None:
            return None
        for name in values:
            if "." in name or not DOTTED_NAME.fullmatch(name):
                raise ValueError(
                    f"third_party_reexports entries must be top-level import names: {name!r}"
                )
        return tuple(dict.fromkeys(values))

    @field_validator("docstring_readers", "attribute_docstring_readers")
    @classmethod
    def _docstring_readers(
        cls, values: tuple[str, ...] | None, info: ValidationInfo
    ) -> tuple[str, ...] | None:
        if values is None:
            return None
        for name in values:
            if "." not in name or not DOTTED_NAME.fullmatch(name):
                raise ValueError(
                    f"{info.field_name} entries must be qualified names: {name!r}"
                )
        return tuple(dict.fromkeys(values))

    @field_validator("bases")
    @classmethod
    def _bases(cls, values: Mapping[str, str] | None) -> Mapping[str, str] | None:
        if values is None:
            return None
        for outside, project in values.items():
            for name in (outside, project):
                if "." not in name or not all(
                    DOTTED_NAME.fullmatch(segment) for segment in name.split(".")
                ):
                    raise ValueError(
                        f"bases entries must be fully qualified class names: {name!r}"
                    )
            if outside == project:
                raise ValueError(f"{outside} cannot replace itself")
        return values

    def configured(self) -> bool:
        return any(
            getattr(self, name) is not None for name in PackagePolicy.model_fields
        )


class RuleLimits(FrozenInputModel):
    anonymous_tuple_min_items: int | None = Field(default=None, ge=2)
    anonymous_dict_min_keys: int | None = Field(
        default=None,
        ge=2,
        description="Minimum distinct fixed string keys in a dictionary return literal (modeling/anonymous-dict-return). Omitted means three.",
    )
    max_module_imports: int | None = None
    max_module_name_parts: int | None = None
    max_positional_parameters: int | None = None
    max_boolean_terms: int | None = None
    max_boolean_nesting: int | None = None
    max_branch_statements: int | None = None
    max_comprehension_loops: int | None = None
    max_constructor_decisions: int | None = None
    max_constructor_parameters: int | None = None
    max_private_definitions: int | None = None


POLICY_OPTIONS = (*PackagePolicy.model_fields, *RuleLimits.model_fields)


def _rule_limits(rules: Mapping[str, RuleSetting]) -> dict[str, int]:
    limits = {}
    for option, key in LIMIT_RULES.items():
        setting = rules.get(key)
        if isinstance(setting, RuleOverride) and setting.max is not None:
            limits[option] = setting.max
    return limits


@dataclass(frozen=True, slots=True)
class PolicyDefaults:
    max_module_imports: int = 20
    max_module_name_parts: int = 2
    module_import_exemptions: tuple[ModuleImportExemption, ...] = (
        "facades",
        "composition_root",
    )
    public_attribute_boundary: PublicAttributeBoundary = "class"
    private_attribute_boundary: PrivateAttributeBoundary = "module"
    max_positional_parameters: int = 5
    max_boolean_terms: int = 5
    max_boolean_nesting: int = 1
    max_branch_statements: int = 10
    max_comprehension_loops: int = 1
    max_constructor_decisions: int = 2
    max_constructor_parameters: int = 8
    anonymous_dict_min_keys: int = 3
    anonymous_tuple_min_items: int = 3
    max_private_definitions: int = 12
    max_uncovered_facade_callers: int = 2
    str_enum_values: StrEnumValueStyle = "explicit"
    forbidden_class_affixes: tuple[str, ...] = ("Base",)
    reexports: ReexportStyle = "all"


POLICY_DEFAULTS = PolicyDefaults()


class _ReasonedStyleValue(FrozenInputModel):
    value: Any
    reason: _PolicyReason


class _ReasonedStyle(PackagePolicy):
    reasons: Mapping[str, _PolicyReason] = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def _inline_reasons(  # smelt: ignore[typing/untyped-dict-return] -- Pydantic builds the serializer from this annotation.
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        data.pop("reasons", None)
        for name, reason in self.reasons.items():
            if name in data:
                data[name] = {"value": data[name], "reason": reason}
        return data

    @model_validator(mode="before")
    @classmethod
    def _read_inline_reasons(cls, raw: object) -> object:
        if not isinstance(raw, dict):
            return raw
        values = dict(raw)
        legacy = values.get("reasons", {})
        if not isinstance(legacy, dict):
            return raw
        reasons = dict(legacy)
        for name in PackagePolicy.model_fields.keys() & values.keys():
            value = values[name]
            if not isinstance(value, dict) or not ({"value", "reason"} & value.keys()):
                continue
            if name in reasons:
                raise ValueError(f"{name} already has a reason in reasons.{name}")
            try:
                setting = _ReasonedStyleValue.model_validate(value)
            except ValidationError as exc:
                raise ValueError(f"{name}: {exc.errors()[0]['msg']}") from exc
            values[name], reasons[name] = setting.value, setting.reason
        if reasons:
            values["reasons"] = reasons
        return values

    @model_validator(mode="after")
    def _reasons_explain_options(self) -> Self:
        for name in self.reasons:
            if name not in POLICY_OPTIONS or getattr(self, name, None) is None:
                raise ValueError(f"reasons.{name} must explain a style option set here")
        return self


class MemberStyleConfig(_ReasonedStyle):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Conventions for a package or workspace member."
        }
    )


class StyleOverride(PackageTarget):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Conventions and rule state choices for matching packages."
        }
    )

    style: MemberStyleConfig = Field(default_factory=MemberStyleConfig)

    rules: Mapping[str, RuleSetting] = Field(
        default_factory=dict,
        description="Rule settings for production findings in this package. Enable individual rules by full name. Families and ALL can only disable source rules. Individual entries override broad entries, and the closest package override wins.",
    )


class PackageContract(PackageBoundary, _ReasonedStyle, RuleLimits):
    model_config = ConfigDict(
        validate_by_name=True, validate_by_alias=True, json_schema_extra=None
    )
    rules: Mapping[str, RuleSetting] = Field(default_factory=dict)
    _style_location: str | None = PrivateAttr(default=None)
    _style_override: bool = PrivateAttr(default=False)
    _override_order: int = PrivateAttr(default=0)

    @property
    def style_location(self) -> str | None:
        return self._style_location

    @property
    def style_override(self) -> bool:
        return self._style_override

    @property
    def override_order(self) -> int:
        return self._override_order

    def with_style_location(
        self, location: str, *, override: bool = False, order: int | None = None
    ) -> Self:
        policy = self.model_copy()
        policy._style_location = location
        policy._style_override = override
        if order is not None:
            policy._override_order = order
        return policy


class FileNamingConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Canonical spellings for project configuration filenames."
        }
    )

    yaml_extension: Literal["yaml", "yml"] | None = Field(
        default=None,
        description="Canonical YAML extension, without a dot (layout/file-name-convention). Omitted means either spelling is allowed. Applies below the project root, including hidden configuration directories, subject to project.exclude.",
    )
    compose_basename: Literal["compose", "docker-compose"] | None = Field(
        default=None,
        description="Canonical Compose basename (layout/file-name-convention), including dotted variants such as compose.override.yaml. The extension is controlled only by yaml_extension. Omitted means either basename is allowed.",
    )


class _ProjectStyle(_ReasonedStyle):
    forbidden_names: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Package and module names to avoid (layout/module-name-convention).",
    )
    file_naming: FileNamingConfig = Field(default_factory=FileNamingConfig)


class StyleConfig(_ProjectStyle):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Project conventions and source-rule settings for matching packages."
        }
    )


class StructureConfig(_ProjectStyle, RuleLimits):
    contracts: Mapping[str, PackageContract] = Field(default_factory=dict)
    canonical_exports: Mapping[str, str] = Field(default_factory=dict)


class RuleParameter(NamedTuple):
    rule: str
    field: str


RECORD_PARAMETERS = {
    "anonymous_dict_min_keys": RuleParameter(
        "modeling/anonymous-dict-return", "min_keys"
    ),
    "anonymous_tuple_min_items": RuleParameter(
        "modeling/anonymous-tuple-record", "min_items"
    ),
}
TEST_PARAMETERS = {
    "expected_values": RuleParameter(
        "tests/parameter-dependent-branch", "expected_values"
    ),
    "max_string_length": RuleParameter("tests/missing-case-id", "max_string_length"),
    "skip_reason_pattern": RuleParameter("tests/missing-skip-reason", "reason_pattern"),
    "duplicate_test_double_min_modules": RuleParameter(
        "tests/duplicate-test-double", "min_modules"
    ),
    "repeated_cleanup": RuleParameter("tests/inline-cleanup", "repeated_cleanup"),
    "polling_loops": RuleParameter("tests/unbounded-wait", "polling_loops"),
    "exception_loops": RuleParameter("tests/independent-case-loop", "exception_loops"),
    "nested_classes": RuleParameter("layout/forbidden-nested-class", "tests"),
}


RULE_PARAMETERS = {
    parameter.field: parameter.rule
    for parameter in (*TEST_PARAMETERS.values(), *RECORD_PARAMETERS.values())
}


class TestsConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Test discovery and shared context, with compiled rule parameters."
        }
    )

    @model_validator(mode="before")
    @classmethod
    def _reject_rule_options(cls, raw: object) -> object:
        if isinstance(raw, dict):
            for key, parameter in TEST_PARAMETERS.items():
                if key in raw:
                    raise ValueError(
                        f"move tests.{key} to rules.{parameter.rule}.{parameter.field}"
                    )
        return raw

    repeated_cleanup: RepeatedCleanup | None = Field(
        default=None,
        description="Group tests/inline-cleanup by repeated resource lifecycle instead of reporting each inline cleanup.",
    )
    polling_loops: bool | None = None
    expected_values: bool | None = None
    max_string_length: int | None = Field(default=None, ge=1)
    exception_loops: bool | None = None
    nested_classes: Permission | None = None

    layout: Literal["mirror", "none"] = Field(
        default="none",
        description="mirror: every test file must mirror a source module.",
    )
    mirror: str = Field(
        default="{path}/test_{module}.py",
        description="Test path relative to the test root; placeholders {root}, {path}, {module}.",
    )
    mirror_suffixes: bool = Field(
        default=False,
        description="Also allow test_<module>_<topic>.py and test_<package>_<topic>.py.",
    )
    unmirrored: tuple[str, ...] = Field(
        default_factory=tuple,
        description='Project-relative globs of tests that mirror no source module, such as integration tests, e.g. ["tests/integration/**"] (tests/misplaced-test). Every other rule still checks them. A complete check reports a pattern that matches no test file.',
    )
    quality_exclude: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Project-relative globs excluded from test-quality checks, independently of test mirroring.",
    )
    forbidden_mock_paths: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Project-relative test globs forbidding recognized unittest.mock, pytest-mock and MonkeyPatch attribute replacement, including fixtures (tests/forbidden-mock). Environment/mapping setup is not counted as MonkeyPatch mocking.",
    )
    assertion_helpers: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Qualified callable names accepted as assertion evidence, e.g. tests.assertions.assert_user.",
    )
    timeout_helpers: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Qualified context managers, wrappers or test decorators known to bound async waits, e.g. tests.timing.deadline. They do not supply assertion evidence or bound synchronous subprocess calls.",
    )
    skip_reason_pattern: str = Field(
        default=r"#\d+|https?://\S+",
        description="Rust regular expression a skip, xfail or rerun reason must contain unless an environment condition explains it (tests/missing-skip-reason). The default accepts an issue reference such as #123 or a link.",
    )
    duplicate_test_double_min_modules: int = Field(
        default=3,
        ge=2,
        description="Minimum number of test modules in a member with doubles for the same port (tests/duplicate-test-double).",
    )

    @field_validator("unmirrored", "quality_exclude", "forbidden_mock_paths")
    @classmethod
    def _test_patterns(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        result: list[str] = []
        for value in values:
            pattern = value.strip().replace("\\", "/")
            if not pattern or escapes_root(pattern):
                raise ValueError(
                    "test globs must be nonempty project-relative paths without '..'"
                )
            result.append(posixpath.normpath(pattern))
        return tuple(dict.fromkeys(result))

    @field_validator("assertion_helpers", "timeout_helpers")
    @classmethod
    def _assertion_helpers(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return check_dotted(values)

    @field_validator("mirror")
    @classmethod
    def _mirror_is_a_file_pattern(cls, value: str) -> str:
        unknown = set(re.findall(r"\{[^}]*\}", value)) - {
            "{path}",
            "{module}",
            "{root}",
        }
        if unknown:
            msg = f'mirror "{value}" has unknown placeholders: {", ".join(sorted(unknown))}'
            raise ValueError(msg)
        if value.count("{module}") != 1 or not value.endswith(".py"):
            msg = f'mirror "{value}" needs one "{{module}}" and must end with ".py"'
            raise ValueError(msg)
        if (
            value.startswith("/")
            or value.count("{path}") > 1
            or value.count("{root}") > 1
        ):
            msg = f'mirror "{value}" must be relative, with {{path}} and {{root}} at most once'
            raise ValueError(msg)
        return value


class IgnoreEntry(FrozenInputModel):
    rule: str = Field(
        description="Rule name, family or ALL to ignore within the specified scope."
    )
    modules: tuple[str, ...] = Field(default_factory=tuple)
    paths: tuple[str, ...] = Field(default_factory=tuple)
    reason: str

    @model_validator(mode="after")
    def _has_scope(self) -> Self:
        if not self.modules and not self.paths:
            msg = "an ignore entry needs `modules` or `paths`"
            raise ValueError(msg)
        if not self.reason.strip():
            msg = "`reason` must not be empty"
            raise ValueError(msg)
        return self


class MemberProjectConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "Exclusions of one workspace member; its roots come from the workspace root."
        }
    )

    exclude: tuple[str | SourceExclusion, ...] = Field(
        default_factory=tuple,
        description="Member-relative path globs or {path, reason} entries; added to the root exclusions.",
    )


class MemberStructureConfig(_ReasonedStyle, RuleLimits):
    contracts: Mapping[str, PackageContract] = Field(default_factory=dict)


class MemberConfig(FrozenInputModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": "A workspace member's own smelt.yml, refining the root policy for its files."
        }
    )

    version: ConfigVersion | None = None
    project: MemberProjectConfig = Field(default_factory=MemberProjectConfig)
    style: MemberStyleConfig = Field(default_factory=MemberStyleConfig)
    overrides: Mapping[str, StyleOverride] = Field(default_factory=dict)
    rules: Mapping[str, RuleSetting] = Field(
        default_factory=dict,
        description="Rule settings for this member's source and test files. They replace the root settings for the same rules; package contracts still win.",
    )
    ignore: tuple[IgnoreEntry, ...] = Field(
        default_factory=tuple,
        description="Rules to skip; paths are relative to the member.",
    )
    architecture: ArchitectureConfig | None = Field(
        default=None,
        description="Features, layers and package APIs for this member. The member declares its own layout. Its layers may import only the libraries it lists in third_party when the workspace root sets third_party.",
    )
    _structure: MemberStructureConfig = PrivateAttr(
        default_factory=MemberStructureConfig
    )

    @property
    def structure(self) -> MemberStructureConfig:
        return self._structure

    @property
    def governs_architecture(self) -> bool:
        return bool(self.architecture and self.architecture.has_layout)

    @model_validator(mode="after")
    def _compile_policy(self) -> Self:
        packages = self.architecture.packages if self.architecture else {}
        style = self.style
        contracts = _combine_packages(packages, self.overrides)
        self._structure = MemberStructureConfig(
            **style.model_dump(
                by_alias=True
            ),  # smelt: ignore[typing/implicit-keyword-contract] -- Copies every style option; a written-out list would silently drop a new one.
            contracts=contracts,
        )
        self._structure = _with_limits(self._structure, self.rules)
        return self

    _packages: tuple[str, ...] = PrivateAttr(default=())

    @property
    def packages(self) -> tuple[str, ...]:
        return self._packages

    def with_packages(self, packages: Iterable[str]) -> Self:
        located = self.model_copy()
        located._packages = tuple(packages)
        return located

    @field_validator("architecture")
    @classmethod
    def _omit_empty_architecture(
        cls, value: ArchitectureConfig | None
    ) -> ArchitectureConfig | None:
        return value if value is not None and value.model_fields_set else None

    @field_validator("rules")
    @classmethod
    def _rule_keys(cls, values: Mapping[str, RuleSetting]) -> Mapping[str, RuleSetting]:
        return _check_rule_keys(values)


class DocsConfig(FrozenInputModel):
    allow: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Only Markdown files matching these project-relative globs are permitted. A leading {member}/ matches each uv workspace member directory. Use {extend: [...]} to add pages to an inherited list.",
    )
    markdown: tuple[str, ...] = Field(
        default_factory=lambda: ("**/*.md",),
        description="Markdown file globs that docs/missing-document-budget covers. A leading {member}/ matches each uv workspace member directory. File budgets and instruction limits retain their own paths.",
    )
    prose_budgets: Mapping[
        str, Annotated[int, Field(ge=0, le=2**63 - 1, strict=True)]
    ] = Field(
        default_factory=dict,
        description="Project-relative file globs and word limits. A leading {member}/ matches each uv workspace member directory. Code blocks in Markdown do not count. The lowest matching limit applies to each file.",
    )

    @field_validator("allow", "markdown")
    @classmethod
    def _document_globs(cls, paths: tuple[str, ...]) -> tuple[str, ...]:
        normalized: list[str] = []
        for raw in paths:
            pattern = document_glob(raw)
            if pattern in normalized:
                raise ValueError(f'duplicate document glob "{pattern}"')
            normalized.append(pattern)
        return tuple(normalized)

    @field_validator("prose_budgets")
    @classmethod
    def _document_patterns(cls, values: Mapping[str, int]) -> Mapping[str, int]:
        budgets: dict[str, int] = {}
        for raw, maximum in values.items():
            pattern = document_glob(raw)
            if pattern in budgets:
                raise ValueError(f'duplicate document glob "{pattern}"')
            budgets[pattern] = maximum
        return budgets


class SmeltConfig(FrozenInputModel):
    version: ConfigVersion
    extensions: tuple[str, ...] = Field(
        default_factory=tuple,
        description="Static .smelt/rules/*.py files, .smelt/ packs (.json) or package:distribution/pack snapshots. Enable each rule separately.",
    )
    project: ProjectConfig
    architecture: ArchitectureConfig = Field(default_factory=ArchitectureConfig)
    style: StyleConfig = Field(default_factory=StyleConfig)
    overrides: Mapping[str, StyleOverride] = Field(default_factory=dict)
    tests: TestsConfig = Field(default_factory=TestsConfig)
    docs: DocsConfig = Field(default_factory=DocsConfig)
    rules: Mapping[str, RuleSetting] = Field(
        default_factory=dict,
        description="Enable individual checks by full name. Use on or off. Families and ALL can only disable rules.",
    )
    ignore: tuple[IgnoreEntry, ...] = Field(
        default_factory=tuple, description="Rules to skip for modules or paths."
    )
    members: Mapping[str, MemberConfig] = Field(
        default_factory=dict,
        description="Workspace member configs by member path, read from each member's own smelt.yml; never written in the root file.",
    )
    _structure: StructureConfig = PrivateAttr(default_factory=StructureConfig)

    @property
    def structure(self) -> StructureConfig:
        return self._structure

    def with_compiled_structure(self, structure: StructureConfig) -> Self:
        scoped = self.model_copy()
        scoped._structure = structure
        return scoped

    @model_validator(mode="after")
    def _compile_policy(self) -> Self:
        style = self.style
        architecture = self.architecture
        parameters = {}
        for option, (name, field) in TEST_PARAMETERS.items():
            rule = self.rules.get(name)
            if (
                isinstance(rule, RuleOverride)
                and (value := getattr(rule, field)) is not None
            ):
                parameters[option] = value
        if parameters:
            object.__setattr__(self, "tests", self.tests.model_copy(update=parameters))
        self._structure = StructureConfig(
            **style.model_dump(
                by_alias=True
            ),  # smelt: ignore[typing/implicit-keyword-contract] -- Copies every style option; a written-out list would silently drop a new one.
            contracts=_combine_packages(architecture.packages, self.overrides),
            canonical_exports=architecture.canonical_exports,
        )
        self._structure = _with_limits(self._structure, self.rules)
        return self

    _rule_layers: tuple[dict[str, RuleSetting], ...] = PrivateAttr(default=())
    _workspace_base: Self | None = PrivateAttr(default=None)
    _declared_project: ProjectConfig | None = PrivateAttr(default=None)
    _workspace_packages: dict[str, tuple[str, ...]] = PrivateAttr(default_factory=dict)

    @property
    def workspace_packages(self) -> Mapping[str, tuple[str, ...]]:
        return self._workspace_packages

    def with_workspace_packages(self, packages: Mapping[str, Iterable[str]]) -> Self:
        scoped = self.model_copy()
        scoped._workspace_packages = {
            path: tuple(names) for path, names in packages.items()
        }
        return scoped

    @property
    def workspace_base(self) -> Self | None:
        if self._workspace_base is None:
            return None
        return self._workspace_base.with_rule_layers(self.rule_layers)

    @property
    def declared_workspace_base(self) -> Self | None:
        if self._workspace_base is None:
            return None
        return self._workspace_base.model_copy(
            update={"project": self._declared_project}
        )

    def with_workspace_base(
        self, base: Self, *, declared_project: ProjectConfig
    ) -> Self:
        scoped = self.model_copy()
        scoped._workspace_base = base
        scoped._declared_project = declared_project
        return scoped

    @property
    def rule_layers(self) -> tuple[Mapping[str, RuleSetting], ...]:
        return self._rule_layers or (self.rules,)

    @property
    def max_patches_per_test(self) -> int | None:
        return _rule_limits(self.rules).get("max_patches_per_test")

    @property
    def max_instruction_words(self) -> int | None:
        return _rule_limits(self.rules).get("max_instruction_words")

    @property
    def max_uncovered_facade_callers(self) -> int:
        return _rule_limits(self.rules).get(
            "max_uncovered_facade_callers",
            POLICY_DEFAULTS.max_uncovered_facade_callers,
        )

    @property
    def strict_coverage(self) -> bool:
        value: RuleSetting | None = None
        for layer in self.rule_layers:
            if UNCOVERED_SOURCE in layer:
                value = layer[UNCOVERED_SOURCE]
        state = value.state if isinstance(value, RuleOverride) else value
        return state not in (None, "off")

    def with_strict_coverage(self) -> Self:
        if self.strict_coverage:
            return self
        return self.with_rule_layers((*self.rule_layers, {UNCOVERED_SOURCE: "on"}))

    def with_rule_layers(self, layers: Iterable[Mapping[str, RuleSetting]]) -> Self:
        layered = self.model_copy()
        layered._rule_layers = tuple(dict(layer) for layer in layers)
        return layered

    @field_validator("rules")
    @classmethod
    def _rule_codes_are_well_formed(
        cls, values: Mapping[str, RuleSetting]
    ) -> Mapping[str, RuleSetting]:
        return _check_rule_keys(values)


def _combine_packages(
    boundaries: Mapping[str, PackageBoundary],
    overrides: Mapping[str, StyleOverride],
) -> dict[str, PackageContract]:
    positions = {name: index for index, name in enumerate(overrides, 1)}
    contracts = {}
    for name in dict.fromkeys((*boundaries, *overrides)):
        if not name.strip():
            raise ValueError("package policy names must not be empty")
        boundary = boundaries.get(name)
        override = overrides.get(name)
        api = boundary.model_dump(by_alias=True) if boundary else {}
        style = (
            {
                **override.style.model_dump(by_alias=True),
                "match": override.match,
                "rules": override.rules,
            }
            if override
            else {}
        )
        if (
            boundary is not None
            and override is not None
            and boundary.match != override.match
        ):
            raise ValueError(
                f'package policy "{name}" must use the same match in architecture.packages and overrides'
            )
        if boundary is not None and not boundary.declares_policy():
            raise ValueError(f"architecture.packages.{name} has no package policy")
        if override is not None and not (override.style.configured() or override.rules):
            raise ValueError(f"overrides.{name} has no style policy")
        contract = PackageContract.model_validate(api | style)
        if override:
            contract = _with_limits(contract, override.rules)
        contracts[name] = (
            contract.with_style_location(
                f"overrides.{name}", override=True, order=positions.get(name)
            )
            if override
            else contract
        )
    return contracts


def _with_limits[T: _ReasonedStyle](policy: T, rules: Mapping[str, RuleSetting]) -> T:
    update: dict[str, object] = {}
    reasons = dict(policy.reasons)
    for option, key in LIMIT_RULES.items():
        if option not in RuleLimits.model_fields:
            continue
        setting = rules.get(key)
        if isinstance(setting, RuleOverride) and setting.max is not None:
            update[option] = setting.max
            if setting.reason is not None:
                reasons[option] = setting.reason
    for option, parameter in RECORD_PARAMETERS.items():
        record = rules.get(parameter.rule)
        if (
            isinstance(record, RuleOverride)
            and (minimum := getattr(record, parameter.field)) is not None
        ):
            update[option] = minimum
            if record.reason:
                reasons[option] = record.reason
    if reasons != policy.reasons:
        update["reasons"] = reasons
    return policy.model_copy(update=update)


def _check_rule_keys(
    values: Mapping[str, RuleSetting],
) -> Mapping[str, RuleSetting]:
    for key in values:
        if key != ALL_RULES and not (_RULE_CODE.match(key) or _RULE_NAME.match(key)):
            msg = (
                f'"{key}" is not a rule name like "architecture/forbidden-layer-dependency", '
                'a family like "modeling" or ALL'
            )
            raise ValueError(msg)
    return values
