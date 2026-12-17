"""Compile member configs into the root policy's equivalent entries."""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING, Any

from smelt.config.errors import ConfigError, ConfigIssue
from smelt.config.models import (
    POLICY_OPTIONS,
    IgnoreEntry,
    PackageContract,
    PackagePolicy,
    SourceExclusion,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.config.models import SmeltConfig


def compile_members(config: SmeltConfig, packages: dict[str, list[str]]) -> SmeltConfig:
    """Turn member structure, ignores and exclusions into root-level equivalents.

    Member rules stay in ``config.members``: they apply by path, so they also
    reach the member's tests. Structure options become one implicit contract per
    member package. More specific overrides belong to that member.
    """
    contracts = dict(config.structure.contracts)
    ignore = list(config.ignore)
    exclude = list(config.project.exclude)
    issues = [
        ConfigIssue(
            f"{section}.{name}.match",
            f'"{policy.match}" can match packages in {", ".join(owners)}; '
            "move the entry to the owning member config",
        )
        for section, entries in (
            ("architecture.packages", config.architecture.packages),
            ("overrides", config.overrides),
        )
        for name, policy in entries.items()
        if (
            owners := [
                path
                for path, names in sorted(packages.items())
                if path and names and policy.match.split(".")[0] in ("*", *names)
            ]
        )
    ]
    for path, member in config.members.items():
        names = packages.get(path, [])
        location = f"members.{path}"
        options = _policy_options(member.structure)
        issues.extend(
            _style_reason_issues(
                options,
                member.structure.reasons,
                f"{location}.style",
                inherited=config.style,
            )
        )
        if options:
            for package in names:
                name = path if len(names) == 1 else f"{path}:{package}"
                contract = PackageContract(
                    match=package,
                    reasons=member.structure.reasons,
                    **options,  # smelt: ignore[typing/implicit-keyword-contract] -- Passes only the options the member sets, so the others inherit.
                )
                contracts[name] = contract.with_style_location(f"{location}.style")
        inherited_style = config.structure.model_copy(update=options)
        for name, contract in member.structure.contracts.items():
            qualified = f"{path}:{name}"
            policy = (
                "overrides" if name in member.overrides else "architecture.packages"
            )
            contract_location = f"{location}.{policy}.{name}"
            if contract.match.split(".")[0] not in names:
                issues.append(
                    ConfigIssue(
                        f"{contract_location}.match",
                        f'"{contract.match}" is outside this member; its packages '
                        f"are {', '.join(names) or 'none'}",
                    )
                )
            if qualified in contracts:
                issues.append(
                    ConfigIssue(
                        contract_location,
                        f'contract name "{qualified}" is already used',
                    )
                )
            issues.extend(
                _style_reason_issues(
                    _policy_options(contract),
                    contract.reasons,
                    contract_location,
                    inherited=inherited_style,
                )
            )
            contracts[qualified] = (
                contract.with_style_location(contract_location, override=True)
                if contract.style_override
                else contract
            )
        ignore.extend(_member_ignore(path, entry) for entry in member.ignore)
        exclude.extend(
            _member_exclusion(path, entry) for entry in member.project.exclude
        )
    if issues:
        raise ConfigError(issues)
    compiled = config.model_copy(
        update={
            "ignore": ignore,
            "project": config.project.model_copy(update={"exclude": exclude}),
            "members": {
                path: member.with_packages(packages.get(path, []))
                for path, member in config.members.items()
            },
        }
    )
    return compiled.with_compiled_structure(
        config.structure.model_copy(update={"contracts": contracts})
    )


def _policy_options(policy: PackagePolicy) -> dict[str, Any]:
    return {
        name: getattr(policy, name)
        for name in POLICY_OPTIONS
        if getattr(policy, name, None) is not None
    }


def _style_reason_issues(
    options: Mapping[str, Any],
    reasons: Mapping[str, str],
    location: str,
    *,
    inherited: PackagePolicy,
) -> list[ConfigIssue]:
    return [
        ConfigIssue(
            f"{location}.{name}",
            "changing the inherited value requires a reason; use {value: ..., reason: ...}",
        )
        for name, value in options.items()
        # A rule entry's max needs no reason; its location already names the rule.
        if name in PackagePolicy.model_fields
        and name not in reasons
        and (other := getattr(inherited, name)) is not None
        and other != value
    ]


def _member_ignore(path: str, entry: IgnoreEntry) -> IgnoreEntry:
    return entry.model_copy(
        update={"paths": [posixpath.join(path, item) for item in entry.paths]}
    )


def _member_exclusion(path: str, entry: str | SourceExclusion) -> str | SourceExclusion:
    if isinstance(entry, str):
        return posixpath.join(path, entry)
    return entry.model_copy(update={"path": posixpath.join(path, entry.path)})
