from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from smelt import __version__
from smelt.config import CONFIG_FILENAME, discover_config
from smelt.config.locations import declares_workspace, raw_config, workspace_of
from smelt.config.schema import schema_version
from smelt.config.source import SourceStore
from smelt.config.workspace import member_config_files
from smelt.engine.migrated_files import MigratedFile, shown_path

from .file_replacement import replace_file
from .ruff_policy import RuffSettings
from .support import CliError

_HEADER = re.compile(r"^# Smelt Policy (\S+)\. `smelt policy sync` writes this file\.")


@dataclass(frozen=True, slots=True)
class PolicyCopy:
    root: Path
    name: str
    expected: str
    installed: str | None

    @property
    def path(self) -> Path:
        return self.root / self.name

    @property
    def version(self) -> str | None:
        if self.installed is not None and (header := _HEADER.match(self.installed)):
            return header[1]
        return None

    @property
    def managed(self) -> bool:
        if self.installed is None:
            return False
        marker = self.expected.splitlines()[1]
        return self.version is not None or marker in self.installed.splitlines()[:2]

    @property
    def current(self) -> bool:
        return self.installed == self.expected

    @property
    def status(self) -> str:
        if self.installed is None:
            return "missing"
        if self.current:
            return "up to date"
        if self.version is not None and self.version != __version__:
            return f"out of date ({self.version})"
        return "modified"

    def write(self) -> None:
        self.path.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.path.parent) as directory:
            staged = Path(directory) / self.path.name
            staged.write_text(self.expected, encoding="utf-8", newline="\n")
            staged.replace(self.path)


@dataclass(frozen=True, slots=True)
class SchemaLine:
    name: str
    version: str
    config: MigratedFile

    @property
    def status(self) -> str:
        return f"schema line out of date ({self.version})"

    def write(self) -> None:
        file = self.config
        replace_file(file.path, file.original, file.content)


@dataclass(frozen=True, slots=True)
class SkillVersion:
    name: str
    status: str


def policy_drift(
    config: Path, copies: tuple[PolicyCopy, ...]
) -> tuple[PolicyCopy | SchemaLine | SkillVersion, ...]:
    outdated = (copy for copy in copies if not copy.current)
    return (*outdated, *outdated_schemas(config), *outdated_skill(config.parent))


def outdated_skill(root: Path) -> tuple[SkillVersion, ...]:
    name = ".agents/skills/smelt/VERSION"
    marker = root / name
    if marker.is_file():
        version = marker.read_text(encoding="utf-8").strip()
        if version != __version__:
            return (SkillVersion(name, f"out of date ({version})"),)
    return ()


def policy_copies(root: Path) -> tuple[PolicyCopy, ...]:
    directory = root / ".smelt"
    if directory.is_symlink() or directory.is_junction():
        raise CliError(f"expected a regular policy directory at {directory}")
    if directory.exists() and not directory.is_dir():
        raise CliError(f"expected a directory at {directory}")
    copies = _copies(root, ".smelt/base.yml", ".smelt/ruff.toml")
    if (
        not (root / "smelt.base.yml").exists()
        and not (root / "ruff.base.toml").exists()
    ):
        return copies
    legacy = _copies(root, "smelt.base.yml", "ruff.base.toml")
    if not any(copy.managed for copy in legacy):
        return copies
    if any(copy.managed for copy in copies):
        raise CliError(
            "Managed policy copies exist both at the root and in .smelt/. Keep one pair and update both extends paths."
        )
    return legacy


def outdated_schemas(config: Path) -> tuple[SchemaLine, ...]:
    if not config.is_file():
        return ()
    config = config.resolve()
    paths = [config]
    if declares_workspace(raw_config(config)):
        paths.extend(member_config_files(config.parent).values())
    outdated = []
    for path in paths:
        file = MigratedFile(path)
        file.update_schema()
        if file.changed and (version := schema_version(file.before)):
            outdated.append(SchemaLine(shown_path(path, config.parent), version, file))
    return tuple(outdated)


def project_config(cwd: Path, custom: str | None) -> Path:
    if custom:
        found = (cwd / custom).resolve()
    else:
        found = discover_config(cwd) or cwd / CONFIG_FILENAME
        if found.parent != cwd and (cwd / "pyproject.toml").is_file():
            found = cwd / CONFIG_FILENAME
    workspace = workspace_of(found, SourceStore())
    if workspace is not None:
        return workspace[0]
    return found


def detached_copies(
    config: Path,
    inputs: tuple[Path, ...],
    ruff: RuffSettings,
    *,
    copies: tuple[PolicyCopy, ...],
) -> list[str]:
    smelt_copy, ruff_copy = copies
    issues = []
    if smelt_copy.path not in inputs:
        issues.append(f"Set extends: [{smelt_copy.name}] in {config.name}.")
    if ruff_copy.path not in ruff.bases:
        target = ruff.path.name
        if target == "pyproject.toml":
            target = "[tool.ruff] in pyproject.toml"
        issues.append(f'Set extend = "{ruff_copy.name}" in {target}.')
    return issues


def ruff_settings(root: Path) -> RuffSettings:
    path = root / "pyproject.toml"
    for name in (".ruff.toml", "ruff.toml"):
        if (root / name).is_file():
            path = root / name
            break
    return RuffSettings.read(path)


def _copies(root: Path, smelt_name: str, ruff_name: str) -> tuple[PolicyCopy, ...]:
    return (
        _copy(root, smelt_name, source="base.yml", overrides="smelt.yml"),
        _copy(
            root,
            ruff_name,
            source="ruff.toml",
            overrides="[tool.ruff] in pyproject.toml",
        ),
    )


def _copy(root: Path, name: str, *, source: str, overrides: str) -> PolicyCopy:
    path = root / name
    is_link = path.is_symlink() or path.is_junction()
    if is_link or (path.exists() and not path.is_file()):
        raise CliError(f"expected a regular policy file at {path}")
    resource = files("smelt").joinpath("policy", source)
    content = resource.read_text(encoding="utf-8")
    if name == ".smelt/ruff.toml":
        content = content.replace('"**/tests/', '"../**/tests/')
    expected = (
        f"# Smelt Policy {__version__}. `smelt policy sync` writes this file.\n"
        f"# Deviations belong in {overrides}.\n\n"
        f"{content}"
    )
    existing = path.read_text(encoding="utf-8") if path.is_file() else None
    return PolicyCopy(root, name, expected, existing)
