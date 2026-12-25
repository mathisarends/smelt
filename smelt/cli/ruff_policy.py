from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Self

from smelt.diagnostics.violation import Violation
from smelt.engine.migrated_files import shown_path

from .support import CliError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from smelt.config.documents import TomlTable

_SELECTOR_EXAMPLES = 6
_RUFF_FILES = (".ruff.toml", "ruff.toml", "pyproject.toml")


@dataclass(frozen=True, slots=True)
class RuffSettings:
    path: Path
    settings: TomlTable
    bases: tuple[Path, ...]
    overrides: tuple[Violation, ...]
    file_exceptions: str | None

    @classmethod
    def read(cls, path: Path) -> Self:
        settings = _ruff_table(path) if path.is_file() else {}
        tables = {path: settings}
        current = path
        extended = settings.get("extend")
        while isinstance(extended, str):
            current = (current.parent / extended).resolve()
            if current in tables:
                raise CliError(f"Ruff configuration cycle at {current}")
            tables[current] = _ruff_table(current) if current.is_file() else {}
            extended = tables[current].get("extend")
        issues, exceptions = _overrides(path.parent, tables)
        return cls(path, settings, tuple(tables)[1:], issues, exceptions)


@dataclass(frozen=True, slots=True)
class _Override:
    key: str
    message: str
    hint: str

    def finding(self, root: Path, path: Path) -> Violation:
        return Violation(
            code=self.key,
            rule="Ruff policy",
            path=shown_path(path, root),
            line=_line(path, self.key),
            message=self.message,
            hint=self.hint,
        )


def declares_ruff(path: Path) -> bool:
    if not path.is_file():
        return False
    tool = _read_toml(path).get("tool")
    return isinstance(tool, dict) and "ruff" in tool


def check_staged_settings(tree: Path, project: Path) -> None:
    directory = project
    seen: set[Path] = set()
    while directory.is_relative_to(tree):
        for name in _RUFF_FILES:
            _check_chain(directory / name, tree, seen)
        directory = directory.parent
    for folder, _, names in project.walk():
        for name in names:
            if name in _RUFF_FILES:
                _check_chain(folder / name, tree, seen)


def _check_chain(path: Path, tree: Path, seen: set[Path]) -> None:
    while path not in seen and path.is_file():
        seen.add(path)
        try:
            target = _ruff_table(path).get("extend")
        except (CliError, UnicodeError):
            return
        if not isinstance(target, str):
            return
        if target.startswith("~") or "$" in target or "\x00" in target:
            raise CliError(
                f"--staged requires a local Ruff extend in {path.relative_to(tree)}"
            )
        parent = Path(os.path.normpath(path.parent / target))
        if not parent.is_relative_to(tree):
            raise CliError(
                f"--staged Ruff extend must stay inside the Git repository in {path.relative_to(tree)}"
            )
        path = parent


def _overrides(
    root: Path, tables: Mapping[Path, TomlTable]
) -> tuple[tuple[Violation, ...], str | None]:
    base = root / ".smelt/ruff.toml"
    if base not in tables:
        base = root / "ruff.base.toml"
    if base not in tables:
        return (), None
    shared = _lint(tables[base])
    extensions: list[str] = []
    seen: set[str] = set()
    issues = []
    exceptions = None
    for path, table in tables.items():
        if path == base:
            break
        lint = _lint(table)
        extensions.extend(_selectors(lint, "extend-select"))
        if (
            "select" not in seen
            and isinstance(lint.get("select"), list)
            and (replacement := _replacement(lint, shared, extensions))
        ):
            issues.append(replacement.finding(root, path))
        if (
            "per-file-ignores" not in seen
            and lint.get("per-file-ignores") is not None
            and lint["per-file-ignores"] != shared.get("per-file-ignores")
        ):
            file = shown_path(path, root)
            line = _line(path, "per-file-ignores")
            exceptions = f"{file}:{line}" if line else file
        seen.update(lint)
    return tuple(issues), exceptions


def _line(path: Path, key: str) -> int | None:
    text = path.read_text(encoding="utf-8")
    for match in re.finditer(rf"""(?<![\w-]){key}(?=["']?\s*[=\].])""", text):
        marked = text[: match.start()] + "smelt_marker" + text[match.end() :]
        try:
            data = tomllib.loads(marked)
        except tomllib.TOMLDecodeError:
            continue
        table = data["tool"]["ruff"] if path.name == "pyproject.toml" else data
        if "smelt_marker" in _lint(table):
            return text.count("\n", 0, match.start()) + 1
    return None


def _lint(table: TomlTable) -> TomlTable:
    lint = table.get("lint")
    return table | lint if isinstance(lint, dict) else table


def _replacement(
    lint: TomlTable, shared: TomlTable, extensions: list[str]
) -> _Override | None:
    base = _selectors(shared, "select")
    selected = _selectors(lint, "select")
    active = selected + extensions
    missing = [code for code in base if not _covered(code, active)]
    if not missing:
        return None
    examples = ", ".join(missing[:_SELECTOR_EXAMPLES])
    if len(missing) > _SELECTOR_EXAMPLES:
        examples += f" and {len(missing) - _SELECTOR_EXAMPLES} more"
    message = (
        f"select replaces the shared Ruff rules. Missing shared selectors: {examples}."
    )
    additions = [code for code in selected if not _covered(code, base + extensions)]
    hint = "Remove select to inherit the shared rules."
    if additions:
        keep = list(dict.fromkeys(_selectors(lint, "extend-select") + additions))
        hint = f"Remove select and set extend-select = {json.dumps(keep)}"
    return _Override("select", message, hint)


def _selectors(lint: TomlTable, key: str) -> list[str]:
    value = lint.get(key)
    return [s for s in value if isinstance(s, str)] if isinstance(value, list) else []


def _covered(code: str, selectors: list[str]) -> bool:
    for prefix in selectors:
        if prefix in ("ALL", code):
            return True
        if code.startswith(prefix) and (prefix == "PL" or code[len(prefix)].isdigit()):
            return True
    return False


def _ruff_table(path: Path) -> TomlTable:
    data = _read_toml(path)
    if path.name == "pyproject.toml":
        tool = data.get("tool")
        ruff = tool.get("ruff", {}) if isinstance(tool, dict) else {}
        if not isinstance(ruff, dict):
            raise CliError(f"expected a [tool.ruff] table in {path.name}")
        return ruff
    return data


def _read_toml(path: Path) -> TomlTable:
    try:
        data: TomlTable = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise CliError(f"cannot read {path.name}: {exc}") from exc
    return data
