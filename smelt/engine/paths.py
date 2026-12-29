from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from smelt.analysis.errors import InvalidOptionError
from smelt.config.architecture import CrossFeatureAllowance
from smelt.config.errors import ConfigIssue, did_you_mean
from smelt.config.models import LIMIT_RULES, POLICY_OPTIONS
from smelt.config.patterns import module_matches, path_matches
from smelt.config.source import SourceStore
from smelt.diagnostics.report import ProjectPaths

if TYPE_CHECKING:
    from collections.abc import Iterator

    from smelt.analysis.context import AnalysisContext
    from smelt.config import LoadedConfig
    from smelt.config.architecture import ArchitectureConfig
    from smelt.config.architecture_file import ArchitectureReference


_POLICY_LABELS = {
    "imports": "import styles",
    "module_docstrings": "module docstring policies",
    "discriminator_name": "discriminator names",
    "discriminator_position": "discriminator positions",
    "module_logger_name": "module logger names",
    "comments": "comment policies",
    "docstrings": "docstring policies",
    "future_annotations": "future annotation policies",
    "private_modules": "private module naming policies",
    "private_attribute_boundary": "private attribute boundaries",
    "ordering": "definition ordering policies",
    "type_dispatch": "type dispatch policies",
}


_MODULE_OVERRIDE_HELP = (
    ", and overrides apply to packages; to turn a rule off in one module, "
    "use an ignore entry with modules or paths and a reason"
)


class _NamedModule(NamedTuple):
    key: str
    module: str


class _PackageOption(NamedTuple):
    package: str
    option: str


def requested_paths(loaded: LoadedConfig, cwd: Path, raw: list[str]) -> tuple[str, ...]:
    store = loaded.source or SourceStore()
    if not raw and loaded.member is not None:
        return (loaded.member,)
    if any(store.resolve(cwd / path) in loaded.inputs for path in raw):
        return ()
    paths = tuple(relative_scope(loaded.root, cwd, p, store=loaded.source) for p in raw)
    config = relative_scope(loaded.root, cwd, str(loaded.path), store=loaded.source)
    return () if config in paths else paths


def relative_scope(
    root: Path, cwd: Path, raw: str, *, store: SourceStore | None = None
) -> str:
    absolute = store.resolve(cwd / raw) if store else (cwd / raw).resolve()
    try:
        return absolute.relative_to(
            store.resolve(root) if store else root.resolve()
        ).as_posix()
    except ValueError:
        path = Path(raw)
        return path.as_posix()


def validate_scope(ctx: AnalysisContext, paths: tuple[str, ...]) -> None:
    known = list(ctx.files.all_check_paths())
    candidates = [*known, *(p.path for p in ctx.files.packages.values())]
    for path in paths:
        if not ctx.store.exists(ctx.root / path):
            msg = f'check path "{path}" does not exist{did_you_mean(path, candidates)}'
            raise InvalidOptionError(msg, option="paths", value=path)
        if not any(within_any(p, (path,)) for p in known):
            msg = (
                f'check path "{path}" contains no analyzed Python source or test files or configured YAML or documentation files; '
                "check project.root_packages, source_roots, test_roots and exclude"
            )
            raise InvalidOptionError(msg, option="paths", value=path)


def within_any(path: str | None, scopes: tuple[str, ...]) -> bool:
    if path is None:
        return False
    for scope in scopes:
        normalized = scope.strip("/")
        if normalized in ("", "."):
            return True
        if path == normalized or path.startswith(f"{normalized}/"):
            return True
    return False


def project_paths(loaded: LoadedConfig) -> ProjectPaths:
    root = (
        loaded.source.resolve(loaded.root) if loaded.source else loaded.root.resolve()
    )
    repository = next(
        (
            directory
            for directory in (root, *root.parents)
            if (directory / ".git").exists()
        ),
        root,
    )
    prefix = root.relative_to(repository).as_posix()
    config = (
        loaded.source.resolve(loaded.path) if loaded.source else loaded.path.resolve()
    )
    return ProjectPaths(
        root=root.as_posix(),
        config=config.as_posix(),
        repository_root=repository.as_posix(),
        repository_prefix="" if prefix == "." else prefix,
    )


def missing_paths(ctx: AnalysisContext, loaded: LoadedConfig) -> list[ConfigIssue]:
    issues: list[ConfigIssue] = []
    project = ctx.config.project
    for index, directory in enumerate(project.source_roots):
        if not ctx.store.is_dir(ctx.root / directory):
            issues.append(
                ConfigIssue(
                    f"project.source_roots[{index}]",
                    f'directory "{directory}" does not exist',
                )
            )
    if ctx.config.tests.layout == "mirror":
        for index, directory in enumerate(project.test_roots):
            if not ctx.store.is_dir(ctx.root / directory):
                issues.append(
                    ConfigIssue(
                        f"project.test_roots[{index}]",
                        f'directory "{directory}" does not exist',
                    )
                )
    for index, package in enumerate(project.root_packages):
        if package in ctx.files.missing_root_packages:
            roots = ", ".join(project.source_roots)
            issues.append(
                ConfigIssue(
                    f"project.root_packages[{index}]",
                    f'package "{package}" is in none of the source roots ({roots})',
                )
            )
    for view, location in _architecture_views(ctx):
        issues.extend(_missing_modules(view, location))
        reference = loaded.architecture_files.get(location)
        if reference is not None and "cross_feature" in reference.fields:
            issues.extend(_unknown_dependencies(view, reference))
        else:
            issues.extend(_unknown_allowed_features(view, location))
    issues.extend(_unmatched_member_globs(ctx))
    issues.extend(_conflicting_package_policies(ctx))
    issues.extend(_unmatched_contracts(ctx))
    return issues


def _conflicting_package_policies(ctx: AnalysisContext) -> list[ConfigIssue]:
    policies: dict[_PackageOption, object] = {}
    issues: list[ConfigIssue] = []
    for contract in ctx.contracts.resolved:
        if not contract.spec.style_override or contract.spec.override_order:
            continue
        for key in POLICY_OPTIONS:
            label = _POLICY_LABELS.get(key, f"{key} settings")
            policy = getattr(contract.spec, key)
            if policy is None:
                continue
            option = _PackageOption(contract.package, key)
            previous = policies.setdefault(option, policy)
            if previous != policy:
                issues.append(
                    ConfigIssue(
                        f"overrides.{contract.name}.{_option_key(key)}",
                        f"conflicting {label} for {contract.package}; use one policy per package",
                    )
                )
    return issues


def _option_key(option: str) -> str:
    if option in LIMIT_RULES:
        return f"rules.{LIMIT_RULES[option]}.max"
    return option


def _architecture_views(ctx: AnalysisContext) -> list[tuple[AnalysisContext, str]]:
    if not ctx.model.parts:
        return [(ctx, "architecture")]
    return [
        (ctx.architecture_view(scope), scope.location)
        for scope in ctx.architecture_scopes
    ]


def _unknown_dependencies(
    ctx: AnalysisContext, reference: ArchitectureReference
) -> Iterator[ConfigIssue]:
    known = ctx.model.features
    for row in reference.dependencies:
        for name in (row.name, *row.targets):
            if name not in known:
                yield ConfigIssue(
                    f"dependencies {row.name}",
                    f'unknown feature "{name}"{did_you_mean(name, known)}',
                    f"{reference.path.as_posix()}:{row.line}",
                )


def _unknown_allowed_features(ctx: AnalysisContext, location: str) -> list[ConfigIssue]:
    issues: list[ConfigIssue] = []
    for index, allowance in enumerate(ctx.config.architecture.cross_feature.allow):
        if not isinstance(allowance, CrossFeatureAllowance):
            continue
        for key, value in (("from", allowance.source), ("to", allowance.target)):
            feature = value.split(".")[0]
            if feature not in ctx.model.features:
                issues.append(
                    ConfigIssue(
                        f"{location}.cross_feature.allow[{index}].{key}",
                        f'unknown feature "{feature}"{did_you_mean(feature, ctx.model.features)}',
                    )
                )
    return issues


def _unmatched_member_globs(ctx: AnalysisContext) -> list[ConfigIssue]:
    members = ctx.workspace.members
    issues: list[ConfigIssue] = []

    def unmatched(location: str, pattern: str) -> None:
        if not any(path_matches(pattern, member) for member in members):
            issues.append(
                ConfigIssue(
                    location,
                    f'"{pattern}" matches no workspace member{did_you_mean(pattern, members)}',
                )
            )

    for pattern, policy in ctx.config.architecture.members.items():
        unmatched(f"architecture.members.{pattern}", pattern)
        for index, target in enumerate(policy.may_depend_on):
            unmatched(f"architecture.members.{pattern}.may_depend_on[{index}]", target)
    return issues


def _missing_modules(ctx: AnalysisContext, location: str) -> list[ConfigIssue]:
    arch = ctx.config.architecture
    files = ctx.files
    packages = sorted(files.packages)
    known = {*files.sources, *files.packages}
    issues: list[ConfigIssue] = []
    features = arch.features
    if features is not None:
        key = "root" if features.root is not None else "pattern"
        package = features.root or (features.pattern or "").rsplit(".", 1)[0]
        if package not in files.packages:
            issues.append(
                ConfigIssue(
                    f"{location}.features.{key}",
                    f'package "{package}" does not exist{did_you_mean(package, packages)}',
                )
            )
        if arch.wiring_scope == "feature":
            issues.extend(
                ConfigIssue(
                    f"{location}.composition_root[{index}]",
                    f'"{module}" is a feature package. Use wiring inside a feature.',
                )
                for index, module in enumerate(arch.composition_root)
                if module in files.packages and module.rpartition(".")[0] == package
            )
    issues.extend(
        ConfigIssue(
            f"{location}.{key}",
            f'module "{module}" does not exist{did_you_mean(module, known)}',
        )
        for key, module in _named_modules(arch)
        if module not in known
    )
    for index, pattern in enumerate(arch.wiring):
        if not any(module_matches(pattern, module) for module in known):
            issues.append(
                ConfigIssue(
                    f"{location}.wiring[{index}]",
                    f'"{pattern}" matches no module',
                )
            )
    return issues


def _named_modules(arch: ArchitectureConfig) -> Iterator[_NamedModule]:
    for index, entry in enumerate(arch.optional_import_entries):
        yield _NamedModule(f"optional_import_entries[{index}]", entry)
    for extra, policy in arch.optional_imports.items():
        for index, entry in enumerate(policy.entries):
            yield _NamedModule(f"optional_imports.{extra}.entries[{index}]", entry)
    for key in ("shared", "composition_root"):
        for index, module in enumerate(getattr(arch, key)):
            yield _NamedModule(f"{key}[{index}]", module)
    for binding in arch.module_bindings():
        yield _NamedModule(binding.key, binding.prefix)


def _unmatched_contracts(ctx: AnalysisContext) -> list[ConfigIssue]:
    matched = {contract.name for contract in ctx.contracts.resolved}
    issues: list[ConfigIssue] = []
    for name, contract in ctx.config.structure.contracts.items():
        if name in matched:
            continue
        override = contract.configured() or bool(contract.rules)
        section = "overrides" if override else "architecture.packages"
        message = f'"{contract.match}" matches no analyzed package'
        if any(module_matches(contract.match, module) for module in ctx.files.sources):
            message = f'"{contract.match}" matches a module but no package'
            if override:
                message += _MODULE_OVERRIDE_HELP
        issues.append(ConfigIssue(f"{section}.{name}.match", message))
    return issues
