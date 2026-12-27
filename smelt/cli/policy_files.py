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
class SkillDrift:
    name: str
    status: str


def policy_drift(
    config: Path, copy: PolicyCopy
) -> tuple[PolicyCopy | SchemaLine | SkillDrift, ...]:
    outdated = () if copy.current else (copy,)
    return (*outdated, *outdated_schemas(config), *_outdated_skill(config.parent))


def policy_copy(root: Path) -> PolicyCopy:
    directory = root / ".smelt"
    if directory.is_symlink() or directory.is_junction():
        raise CliError(f"expected a regular policy directory at {directory}")
    if directory.exists() and not directory.is_dir():
        raise CliError(f"expected a directory at {directory}")
    copy = _copy(root, ".smelt/base.yml")
    if not (root / "smelt.base.yml").exists():
        return copy
    legacy = _copy(root, "smelt.base.yml")
    if not legacy.managed:
        return copy
    if copy.managed:
        raise CliError(
            "Managed policy copies exist both at the root and in .smelt/. "
            "Keep one base and update the extends path."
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


def _outdated_skill(root: Path) -> tuple[SkillDrift, ...]:
    marker_name = ".agents/skills/smelt/VERSION"
    marker = root / marker_name
    if not marker.is_file():
        return ()
    skill = marker.with_name("SKILL.md")
    name = skill.relative_to(root).as_posix()
    if not skill.is_file():
        return (SkillDrift(name, "missing"),)
    version = marker.read_text(encoding="utf-8").strip()
    if version != __version__:
        return (SkillDrift(marker_name, f"out of date ({version})"),)
    bundled = files("smelt").joinpath("skills", "smelt", "SKILL.md")
    expected = bundled.read_bytes().replace(b"\r\n", b"\n")
    if skill.read_bytes().replace(b"\r\n", b"\n") != expected:
        return (SkillDrift(name, "modified"),)
    return ()


def _copy(root: Path, name: str) -> PolicyCopy:
    path = root / name
    is_link = path.is_symlink() or path.is_junction()
    if is_link or (path.exists() and not path.is_file()):
        raise CliError(f"expected a regular policy file at {path}")
    resource = files("smelt").joinpath("policy", "base.yml")
    content = resource.read_text(encoding="utf-8")
    expected = (
        f"# Smelt Policy {__version__}. `smelt policy sync` writes this file.\n"
        "# Deviations belong in smelt.yml.\n\n"
        f"{content}"
    )
    existing = path.read_text(encoding="utf-8") if path.is_file() else None
    return PolicyCopy(root, name, expected, existing)
