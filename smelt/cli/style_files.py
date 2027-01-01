from __future__ import annotations

import tempfile
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from smelt import __version__
from smelt.config import CONFIG_FILENAME, ConfigError, discover_config
from smelt.config.composition import compose_config
from smelt.config.locations import declares_workspace, raw_config, workspace_of
from smelt.config.schema import schema_version
from smelt.config.source import SourceStore, style_version
from smelt.config.workspace import member_config_files
from smelt.engine.migrated_files import MigratedFile, shown_path

from .file_replacement import replace_file
from .support import CliError


@dataclass(frozen=True, slots=True)
class StyleCopy:
    root: Path
    name: str
    expected: str
    installed: str | None

    @property
    def path(self) -> Path:
        return self.root / self.name

    @property
    def version(self) -> str | None:
        return style_version(self.installed or "")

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


def style_drift(
    config: Path, copy: StyleCopy
) -> tuple[StyleCopy | SchemaLine | SkillDrift, ...]:
    outdated = () if copy.current else (copy,)
    return (*outdated, *outdated_schemas(config), *_outdated_skill(config.parent))


def style_copy(root: Path) -> StyleCopy:
    path = settings_directory(root) / "style.yml"
    if (
        path.is_symlink()
        or path.is_junction()
        or (path.exists() and not path.is_file())
    ):
        raise CliError(f"expected a regular style file at {path}")
    resource = files("smelt").joinpath("policy", "style.yml")
    content = resource.read_text(encoding="utf-8")
    expected = (
        f"# Smelt House Style {__version__}. `smelt style sync` writes this file.\n"
        "# Keep your changes in smelt.yml.\n\n"
        f"{content}"
    )
    existing = path.read_text(encoding="utf-8") if path.is_file() else None
    return StyleCopy(root, ".smelt/style.yml", expected, existing)


def extends_copy(config: Path, copy: StyleCopy) -> bool:
    try:
        return copy.path.resolve() in compose_config(config, SourceStore()).files
    except ConfigError:
        return False


def settings_directory(root: Path) -> Path:
    directory = root / ".smelt"
    if directory.is_symlink() or directory.is_junction():
        raise CliError(f"expected a regular settings directory at {directory}")
    if directory.exists() and not directory.is_dir():
        raise CliError(f"expected a directory at {directory}")
    return directory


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
