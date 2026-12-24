from __future__ import annotations

import re
import tempfile
import tomllib
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.config import CONFIG_FILENAME, discover_config
from smelt.config.locations import declares_workspace, raw_config, workspace_of
from smelt.config.schema import schema_version
from smelt.config.source import SourceStore
from smelt.config.workspace import member_config_files
from smelt.engine.migrated_files import MigratedFile, shown_path

from .file_replacement import replace_file
from .support import CliError

if TYPE_CHECKING:
    from smelt.config.documents import TomlTable

_HEADER = re.compile(r"^# Smelt Policy (\S+)\. `smelt policy sync` writes this file\.")


@dataclass(frozen=True, slots=True)
class PolicyCopy:
    path: Path
    expected: str
    installed: str | None

    @property
    def name(self) -> str:
        return self.path.name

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
class RuffSettings:
    path: Path
    settings: TomlTable
    bases: tuple[Path, ...]


def policy_drift(config: Path) -> tuple[PolicyCopy | SchemaLine, ...]:
    copies = policy_copies(config.parent)
    outdated = (copy for copy in copies if not copy.current)
    return (*outdated, *outdated_schemas(config))


def policy_copies(root: Path) -> tuple[PolicyCopy, ...]:
    return (
        _copy(root / "smelt.base.yml", "base.yml", "smelt.yml"),
        _copy(root / "ruff.base.toml", "ruff.toml", "[tool.ruff] in pyproject.toml"),
    )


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


def detached_copies(config: Path, inputs: tuple[Path, ...]) -> list[str]:
    root = config.parent
    issues = []
    if root / "smelt.base.yml" not in inputs:
        issues.append(f"Set extends: [smelt.base.yml] in {config.name}.")
    ruff = ruff_settings(root)
    if root / "ruff.base.toml" not in ruff.bases:
        target = ruff.path.name
        if target == "pyproject.toml":
            target = "[tool.ruff] in pyproject.toml"
        issues.append(f'Set extend = "ruff.base.toml" in {target}.')
    return issues


def ruff_settings(root: Path) -> RuffSettings:
    path = root / "pyproject.toml"
    for name in (".ruff.toml", "ruff.toml"):
        if (root / name).is_file():
            path = root / name
            break
    settings = _ruff_table(path) if path.is_file() else {}
    bases = []
    current = path
    extended = settings.get("extend")
    while isinstance(extended, str):
        current = (current.parent / extended).resolve()
        if current == path or current in bases:
            raise CliError(f"Ruff configuration cycle at {current}")
        bases.append(current)
        if not current.is_file():
            break
        extended = _ruff_table(current).get("extend")
    return RuffSettings(path, settings, tuple(bases))


def _copy(path: Path, source: str, overrides: str) -> PolicyCopy:
    if (
        path.is_symlink()
        or path.is_junction()
        or (path.exists() and not path.is_file())
    ):
        raise CliError(f"expected a regular policy file at {path}")
    resource = files("smelt").joinpath("policy", source)
    expected = (
        f"# Smelt Policy {__version__}. `smelt policy sync` writes this file.\n"
        f"# Deviations belong in {overrides}.\n\n"
        f"{resource.read_text(encoding='utf-8')}"
    )
    existing = path.read_text(encoding="utf-8") if path.is_file() else None
    return PolicyCopy(path, expected, existing)


def _ruff_table(path: Path) -> TomlTable:
    try:
        data: TomlTable = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise CliError(f"cannot read {path.name}: {exc}") from exc
    if path.name == "pyproject.toml":
        tool = data.get("tool")
        ruff = tool.get("ruff", {}) if isinstance(tool, dict) else {}
        if not isinstance(ruff, dict):
            raise CliError(f"expected a [tool.ruff] table in {path.name}")
        return ruff
    return data
