from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING

from .errors import ConfigError, ConfigIssue
from .models import (
    POLICY_OPTIONS,
    IgnoreEntry,
    PackageContract,
    PackagePolicy,
    SourceExclusion,
)

if TYPE_CHECKING:
    from .models import MemberStructureConfig, SmeltConfig


def compile_members(config: SmeltConfig, packages: dict[str, list[str]]) -> SmeltConfig:
    contracts = dict(config.structure.contracts)
    ignore = list(config.ignore)
    exclude = list(config.project.exclude)
    issues = _shared_match_issues(config, packages)
    for path, member in config.members.items():
        names = packages.get(path, [])
        location = f"members.{path}"
        issues.extend(
            _style_reason_issues(
                member.structure,
                f"{location}.style",
                inherited=config.style,
            )
        )
        if _declared_options(member.structure):
            for package in names:
                name = path if len(names) == 1 else f"{path}:{package}"
                contract = _with_options(
                    PackageContract(match=package), member.structure
                ).model_copy(update={"reasons": member.structure.reasons})
                contracts[name] = contract.with_style_location(f"{location}.style")
        inherited_style = _with_options(config.structure, member.structure)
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
                    contract,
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
            "ignore": tuple(ignore),
            "project": config.project.model_copy(update={"exclude": tuple(exclude)}),
            "members": {
                path: member.with_packages(packages.get(path, []))
                for path, member in config.members.items()
            },
        }
    )
    return compiled.with_compiled_structure(
        config.structure.model_copy(update={"contracts": contracts})
    )


def _shared_match_issues(
    config: SmeltConfig, packages: dict[str, list[str]]
) -> list[ConfigIssue]:
    issues: list[ConfigIssue] = []
    member_packages = {path: names for path, names in sorted(packages.items()) if path}
    for section, entries in (
        ("architecture.packages", config.architecture.packages),
        ("overrides", config.overrides),
    ):
        for name, policy in entries.items():
            top_level = policy.match.split(".")[0]
            owners = [
                path
                for path, names in member_packages.items()
                if names and top_level in ("*", *names)
            ]
            if owners:
                issues.append(
                    ConfigIssue(
                        f"{section}.{name}.match",
                        f'"{policy.match}" can match packages in {", ".join(owners)}; '
                        "move the entry to the owning member config",
                    )
                )
    return issues


def _declared_options(policy: PackagePolicy) -> tuple[str, ...]:
    return tuple(
        name for name in POLICY_OPTIONS if getattr(policy, name, None) is not None
    )


def _with_options[P: PackagePolicy](policy: P, source: PackagePolicy) -> P:
    options = {name: getattr(source, name) for name in _declared_options(source)}
    return policy.model_copy(update=options)


def _style_reason_issues(
    policy: MemberStructureConfig | PackageContract,
    location: str,
    *,
    inherited: PackagePolicy,
) -> list[ConfigIssue]:
    unexplained = [
        name
        for name in _declared_options(policy)
        if name in PackagePolicy.model_fields and name not in policy.reasons
    ]
    return [
        ConfigIssue(
            f"{location}.{name}",
            "changing the inherited value requires a reason; use {value: ..., reason: ...}",
        )
        for name in unexplained
        if getattr(inherited, name) not in (None, getattr(policy, name))
    ]


def _member_ignore(path: str, entry: IgnoreEntry) -> IgnoreEntry:
    return entry.model_copy(
        update={"paths": tuple(posixpath.join(path, item) for item in entry.paths)}
    )


def _member_exclusion(path: str, entry: str | SourceExclusion) -> str | SourceExclusion:
    if isinstance(entry, str):
        return posixpath.join(path, entry)
    return entry.model_copy(update={"path": posixpath.join(path, entry.path)})
