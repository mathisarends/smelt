"""Translate schema validation errors into issues at the user's YAML keys."""

from __future__ import annotations

import types
import typing
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from smelt.config.errors import (
    UPGRADE_GUIDE_URL,
    ConfigIssue,
    did_you_mean,
    format_loc,
)
from smelt.config.models import LIMIT_RULES, SmeltConfig

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import ValidationError


def issues_from_validation(
    exc: ValidationError, *, prefix: tuple[str, ...] = ()
) -> list[ConfigIssue]:
    issues: list[ConfigIssue] = []
    allowance_prefix = ("architecture", "cross_feature", "allow")
    branch_index = len(allowance_prefix) + 1
    exclusion_prefix = ("project", "exclude")
    exclusion_branch_index = len(exclusion_prefix) + 1
    for error in exc.errors():
        loc = _rule_setting_location((*prefix, *error["loc"]), value=error.get("input"))
        if loc is None:
            continue
        # Expose YAML keys, not the internal branches of the allowance union.
        if loc[: len(allowance_prefix)] == allowance_prefix and len(loc) > branch_index:
            branch = str(loc[branch_index])
            if branch == "str" and isinstance(error.get("input"), dict):
                continue
            if (
                len(loc) == branch_index + 1
                and branch.startswith("function-after")
                and isinstance(error.get("input"), str)
            ):
                continue
            loc = (*loc[:branch_index], *loc[branch_index + 1 :])
        elif (
            loc[: len(exclusion_prefix)] == exclusion_prefix
            and len(loc) > exclusion_branch_index
        ):
            branch = str(loc[exclusion_branch_index])
            if branch == "str" and isinstance(error.get("input"), dict):
                continue
            if (
                len(loc) == exclusion_branch_index + 1
                and branch == "SourceExclusion"
                and isinstance(error.get("input"), str)
            ):
                continue
            loc = (*loc[:exclusion_branch_index], *loc[exclusion_branch_index + 1 :])
        message = str(error["msg"]).removeprefix("Value error, ")
        if error["type"] == "extra_forbidden":
            key = str(loc[-1])
            known = _known_fields(SmeltConfig, loc[:-1])
            message = _unknown_key_message(key, known, loc)
        elif error["type"] == "missing":
            message = "required key is missing"
        elif error["type"] == "literal_error":
            message = f"{message}, got {error.get('input')!r}"
        issues.append(ConfigIssue(format_loc(loc), message))
    return issues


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


def _rule_setting_location(
    loc: tuple[str | int, ...], *, value: object
) -> tuple[str | int, ...] | None:
    """Show the supplied severity/object branch at the actual YAML key."""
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
            + f"; this switch was removed: configure rules.{_REMOVED_SWITCHES[key]} with error, warning, hint or off instead"
        )
    if key == "enabled" and "ordering" in loc:
        return message + "; enable or disable rules.layout/definition-order instead"
    if key == "preset":
        return message + "; list rules individually or extend a local base file"
    return message


_RETIRED_POLICY_KEYS: dict[tuple[str, ...], str] = {
    (
        "architecture",
        "modules",
    ): "architecture.modules was removed; run smelt config migrate to move the assignments to architecture.layers.<layer>.modules",
    ("structure",): "structure was replaced by style and architecture.packages",
    (
        "plugins",
    ): "plugins was removed together with project-defined rules; delete the key, the rule modules it lists and every rules, ignore and suppression entry naming their rules",
    (
        "architecture",
        "imports",
    ): "architecture.imports was renamed to architecture.import_graph",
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
    ): "call_argument_kinds was removed. Set rules.complexity/inline-call-argument in this scope to review awaited results, comprehensions and generator reductions together",
    ("unmirrored",): "unmirrored was renamed to mirror_exclude",
    ("forbid_mocks_in",): "forbid_mocks_in was renamed to forbidden_mock_paths",
    (
        "project",
        "coverage",
    ): "project.coverage was replaced by the rule; set rules.architecture/uncovered-source to error (smelt config migrate does this)",
    **{
        (option,): f"{option} moved into the rule entry; write "
        f"rules: {{{name}: {{severity: ..., max: ...}}}} in the same scope "
        "(smelt config migrate does this)"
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
    if origin is list and args:
        return args[0]
    if origin is dict and len(args) == 2:  # noqa: PLR2004 -- A parameterized dict has a key type and a value type.
        return args[1]
    return None


def _unwrap_optional(annotation: Any) -> Any:
    origin = typing.get_origin(annotation)
    if origin is types.UnionType or origin is typing.Union:
        args = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation
