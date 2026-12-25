from __future__ import annotations

import json
import posixpath
import re
import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

from smelt.diagnostics.violation import Violation
from smelt.engine.migrated_files import shown_path

from .support import CliError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from smelt.config.documents import TomlTable

_SELECTOR_EXAMPLES = 6


@dataclass(frozen=True, slots=True)
class RuffSettings:
    path: Path
    settings: TomlTable
    bases: Mapping[Path, TomlTable]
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
        del tables[path]
        return cls(path, settings, tables, issues, exceptions)

    def missing_roots(self, roots: tuple[str, ...]) -> list[str]:
        paths = [root for root in roots if root.endswith("/src")]
        if not paths:
            return []
        patterns = next(
            (
                table["src"]
                for table in (self.settings, *self.bases.values())
                if "src" in table
            ),
            [".", "src"],
        )
        if not isinstance(patterns, list):
            return []
        covered: set[Path] = set()
        for pattern in patterns:
            if not isinstance(pattern, str):
                continue
            directory = posixpath.normpath(pattern.replace("\\", "/"))
            if "*" in directory or "?" in directory or "[" in directory:
                try:
                    covered.update(self.path.parent.glob(directory))
                except (ValueError, NotImplementedError):
                    continue
            else:
                covered.add(self.path.parent / directory)
        return [root for root in paths if self.path.parent / root not in covered]

    def repetition(self, location: tuple[str, ...], value: object) -> str:
        if isinstance(value, (str, int, float)):
            for table in self.bases.values():
                previous = _option(table, location)
                if previous is not None:
                    return (
                        "  (redundant)"
                        if type(previous) is type(value) and previous == value
                        else ""
                    )
        if not isinstance(value, list) or not value:
            return ""
        lint = _lint(self.settings)
        match location:
            case ("lint", "extend-select") if "select" not in lint:
                repeated = self._repeated_selectors(value)
            case ("lint", "extend-per-file-ignores", pattern):
                codes = self._ignored(pattern)
                repeated = [
                    code
                    for code in value
                    if isinstance(code, str) and _covered(code, codes)
                ]
            case _:
                return ""
        if not repeated:
            return ""
        if len(repeated) == len(value):
            return "  (redundant)"
        return f"  (redundant: {', '.join(repeated)})"

    def _repeated_selectors(self, selectors: list[object]) -> list[str]:
        codes: list[str] = []
        ignored = _selectors(_lint(self.settings), "ignore")
        for table in self.bases.values():
            lint = _lint(table)
            ignored.extend(_selectors(lint, "ignore"))
            codes.extend(_selectors(lint, "extend-select"))
            if "select" in lint:
                codes.extend(_selectors(lint, "select"))
                break
        active = [code for code in selectors if isinstance(code, str)]
        return [
            code
            for code in active
            if _covered(code, codes) and not _covered(code, ignored)
        ]

    def _ignored(self, pattern: str) -> list[str]:
        codes: list[str] = []
        replaced = "per-file-ignores" in _lint(self.settings)
        for path, table in self.bases.items():
            lint = _lint(table)
            for key in ("extend-per-file-ignores", "per-file-ignores"):
                patterns = lint.get(key)
                if not isinstance(patterns, dict):
                    continue
                if key == "per-file-ignores":
                    if replaced:
                        continue
                    replaced = True
                for glob in patterns:
                    if _same_pattern(self.path, pattern, base=path, glob=glob):
                        codes.extend(_selectors(patterns, glob))
        return codes


def _same_pattern(path: Path, pattern: str, *, base: Path, glob: str) -> bool:
    prefix = posixpath.relpath(base.parent.as_posix(), path.parent.as_posix())
    inherited = posixpath.normpath(posixpath.join(prefix, glob))
    return inherited in (pattern, f"**/{pattern}")


def _option(table: TomlTable, location: tuple[str, ...]) -> object:
    current: object = table
    for key in location:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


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
