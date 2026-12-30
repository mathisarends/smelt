from __future__ import annotations

import types
import typing
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from .errors import (
    UPGRADE_GUIDE_URL,
    ConfigIssue,
    did_you_mean,
    format_loc,
)
from .models import LIMIT_RULES, SmeltConfig

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import ValidationError
    from pydantic_core import ErrorDetails


_YAML_TYPE_MESSAGES = {
    "tuple_type": "Input should be a valid list",
    "mapping_type": "Input should be a valid dictionary",
}
_ENTRY_MODELS = {
    ("architecture", "cross_feature", "allow"): "function-after",
    ("project", "exclude"): "SourceExclusion",
}
_REMOVED_SWITCHES = {
    "member_visibility": "visibility/prefer-private-symbol",
    "static_methods": "layout/misplaced-static-helper",
    "instance_assignments": "idioms/bundled-instance-assignment",
    "forbid_private_imports": "tests/private-access",
    "forbid_string_patch_targets": "tests/string-patch-target",
    "require_assertions": "tests/missing-outcome-check",
    "require_non_vacuous_assertions": "tests/vacuous-assertion",
    "review_test_deadlines": "tests/unbounded-wait",
    "review_case_loops": "tests/independent-case-loop",
    "review_async_mock_assertions": "tests/missing-await-assertion",
    "review_test_only_public_functions": "visibility/prefer-private-symbol",
    "review_test_only_public_attributes": "visibility/prefer-private-symbol",
}


def issues_from_validation(
    exc: ValidationError, *, prefix: tuple[str, ...] = ()
) -> list[ConfigIssue]:
    issues: list[ConfigIssue] = []
    for error in exc.errors():
        value = error.get("input")
        loc = _rule_setting_location((*prefix, *error["loc"]), value=value)
        if loc is not None:
            loc = _entry_location(loc, value=value)
        if loc is not None:
            issues.append(
                ConfigIssue(format_loc(_layer_location(loc)), _message(error, loc))
            )
    return issues


def _layer_location(loc: tuple[str | int, ...]) -> tuple[str | int, ...]:
    match loc:
        case ("members", member, *rest):
            return ("members", member, *_layer_location(tuple(rest)))
        case ("architecture", "layers", name, "may_depend_on", *rest):
            return ("architecture", "layers", name, *rest)
        case ("architecture", "layers", name, "modules", *rest):
            return ("architecture", "layer_modules", name, *rest)
    return loc


def _message(error: ErrorDetails, loc: tuple[str | int, ...]) -> str:
    match error["type"]:
        case "extra_forbidden":
            known = _known_fields(SmeltConfig, loc[:-1])
            return _unknown_key_message(str(loc[-1]), known, loc)
        case "missing":
            return "required key is missing"
    message = _YAML_TYPE_MESSAGES.get(
        error["type"], error["msg"].removeprefix("Value error, ")
    )
    if error["type"] == "literal_error":
        return f"{message}, got {error.get('input')!r}"
    return message


def _entry_location(
    loc: tuple[str | int, ...], *, value: object
) -> tuple[str | int, ...] | None:
    for path, model in _ENTRY_MODELS.items():
        index = len(path) + 1
        if loc[: len(path)] != path or len(loc) <= index:
            continue
        branch = str(loc[index])
        is_text = isinstance(value, str)
        if branch == "str" and isinstance(value, dict):
            return None
        if is_text and len(loc) == index + 1 and branch.startswith(model):
            return None
        return (*loc[:index], *loc[index + 1 :])
    return loc


def _rule_setting_location(
    loc: tuple[str | int, ...], *, value: object
) -> tuple[str | int, ...] | None:
    for index, branch in enumerate(loc):
        if index < 2 or loc[index - 2] != "rules":  # noqa: PLR2004 - map key and union branch follow rules
            continue
        if branch == "RuleOverride" or (
            str(branch).startswith("function-after[")
            and str(branch).endswith(", RuleOverride]")
        ):
            if len(loc) == index + 1 and not isinstance(value, dict):
                return None
            return (*loc[:index], *loc[index + 1 :])
        if str(branch).startswith("literal["):
            if isinstance(value, dict):
                return None
            return (*loc[:index], *loc[index + 1 :])
    return loc


def _unknown_key_message(key: str, known: list[str], loc: tuple[str | int, ...]) -> str:
    path = tuple(str(item) for item in loc[-2:])
    if retired := _RETIRED_POLICY_KEYS.get(path) or _RETIRED_POLICY_KEYS.get((key,)):
        return f"{retired}; see {UPGRADE_GUIDE_URL}"
    message = f'unknown key "{key}"{did_you_mean(key, known)}'
    if key in _REMOVED_SWITCHES:
        return (
            message
            + f"; this switch was removed: configure rules.{_REMOVED_SWITCHES[key]} with on or off instead"
        )
    if key == "enabled" and "ordering" in loc:
        return message + "; enable or disable rules.layout/definition-order instead"
    if key == "preset":
        return message + "; list rules individually or extend a local base file"
    return message


_RETIRED_POLICY_KEYS: dict[tuple[str, ...], str] = {
    (
        "debt",
    ): "debt was removed. Use Smelt 0.40.0 to review the baseline with smelt debt --show and smelt check --no-debt before removing this key",
    (
        "architecture",
        "modules",
    ): "architecture.modules was removed; use Smelt 0.40.0 for legacy configs, then run smelt config migrate to move layer assignments to architecture.layer_modules.<layer>",
    ("structure",): "structure was replaced by style and architecture.packages",
    (
        "plugins",
    ): "plugins was removed together with project-defined rules; delete the key, the rule modules it lists and every rules, ignore and suppression entry naming their rules",
    (
        "architecture",
        "imports",
    ): "architecture.imports was renamed to architecture.import_graph",
    ("docs", "budgets"): "docs.budgets was renamed to docs.prose_budgets",
    (
        "style",
        "contracts",
    ): "use overrides for conventions and architecture.packages for package APIs",
    (
        "style",
        "canonical_exports",
    ): "canonical_exports moved to architecture.canonical_exports",
    ("bundle_imports_at",): "bundle_imports_at was renamed to min_imports_to_bundle",
    ("export_at",): "export_at was renamed to min_importers_to_export",
    (
        "module_import_exempt",
    ): "module_import_exempt was renamed to module_import_exemptions",
    (
        "call_argument_kinds",
    ): "call_argument_kinds was removed. Set complexity/inline-await-argument, complexity/inline-comprehension-argument or complexity/inline-aggregate-argument under rules in this scope",
    (
        "tests",
        "mirror_exclude",
    ): "tests.mirror_exclude was removed. Run smelt config migrate --write to move its paths to an ignore entry for tests/misplaced-test, which gives a reason",
    (
        "unmirrored",
    ): "unmirrored was removed. List the paths in an ignore entry for tests/misplaced-test",
    ("forbid_mocks_in",): "forbid_mocks_in was renamed to forbidden_mock_paths",
    (
        "project",
        "coverage",
    ): "project.coverage was replaced by the rule; set rules.architecture/uncovered-source to on",
    **{
        (option,): f"{option} moved into the rule entry; write "
        f"rules: {{{name}: {{state: on, max: ...}}}} in the same scope"
        for option, name in LIMIT_RULES.items()
    },
}


def _known_fields(model: type[BaseModel], loc: Sequence[str | int]) -> list[str]:
    current: Any = model
    for item in loc:
        current = _step(current, item)
        if current is None:
            return []
    if isinstance(current, type) and issubclass(current, BaseModel):
        return [field.alias or name for name, field in current.model_fields.items()]
    return []


def _step(annotation: Any, item: str | int) -> Any:
    annotation = _unwrap_optional(annotation)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        field = annotation.model_fields.get(str(item))
        return field.annotation if field else None
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is tuple and args:
        return args[0]
    if origin in (dict, Mapping) and len(args) == 2:  # noqa: PLR2004 -- A parameterized mapping has a key type and a value type.
        return args[1]
    return None


def _unwrap_optional(annotation: Any) -> Any:
    origin = typing.get_origin(annotation)
    if origin is types.UnionType or origin is typing.Union:
        args = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation
