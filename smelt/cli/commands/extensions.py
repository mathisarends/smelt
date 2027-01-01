from __future__ import annotations

import json
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from smelt.analysis.native import request
from smelt.cli.file_replacement import replace_file
from smelt.cli.style_files import project_config
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError, Console
from smelt.config.composition import compose_config
from smelt.config.extensions import REMOVED_PACK_SOURCES, PackSource, pack_source
from smelt.config.source import SourceStore
from smelt.rules.packs import build_pack

if TYPE_CHECKING:
    import argparse


class _Snapshot(NamedTuple):
    path: Path
    original: bytes | None
    content: bytes

    @property
    def current(self) -> bool:
        return (
            self.original is not None
            and self.original.replace(b"\r\n", b"\n") == self.content
        )

    def write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.original is None:
            with self.path.open("xb") as file:
                file.write(self.content)
        else:
            replace_file(self.path, self.original, self.content)


def extensions(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    if args.action == "build":
        return _build(args, console, cwd)
    config = project_config(cwd, args.config)
    snapshots = _snapshots(config)
    stale = False
    for snapshot in snapshots:
        name = snapshot.path.relative_to(config.parent).as_posix()
        if snapshot.current:
            console.print(f"  {name}  up to date")
        elif args.action == "check":
            stale = True
            console.print(f"  {name}  missing or outdated")
        else:
            snapshot.write()
            console.print(f"  Wrote {name}")
    if stale:
        console.print("Run smelt extensions sync and commit the updated packs.")
        return EXIT_VIOLATIONS
    if not snapshots:
        console.print("No package sources configured in extensions.")
    return EXIT_OK


def _build(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    source = cwd / args.source
    if source.suffix != ".py":
        raise CliError("Expected a Python declaration file ending in .py")
    name, text = build_pack(source)
    path = cwd / args.output if args.output else _destination(cwd, name)
    if path.suffix != ".json" or path.resolve() != path:
        raise CliError(f"Expected a JSON file without symbolic links, got {path}")
    original = path.read_bytes() if path.exists() else None
    if original is not None:
        data = json.loads(original.decode("utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("namespace") != name
            or data.get("format") not in (1, 2)
            or not isinstance(data.get("rules"), list)
        ):
            raise CliError(f"Refusing to overwrite an unrelated file at {path}")
    snapshot = _Snapshot(path, original, text.encode("utf-8"))
    shown = (path.relative_to(cwd) if path.is_relative_to(cwd) else path).as_posix()
    if snapshot.current:
        console.print(f"  {shown}  up to date")
    elif args.check:
        console.print(f"  {shown}  missing or outdated")
        return EXIT_VIOLATIONS
    else:
        snapshot.write()
        console.print(f"  Wrote {shown}")
    return EXIT_OK


def _destination(root: Path, name: str) -> Path:
    package = name.replace("-", "_")
    matches = [
        path for path in (root / "src" / package, root / package) if path.is_dir()
    ]
    if len(matches) != 1:
        raise CliError(
            f"Cannot identify a single package directory for {name}. Specify --output PATH/{name}.json"
        )
    return matches[0] / "smelt" / f"{name}.json"


def _snapshots(config: Path) -> list[_Snapshot]:
    patterns = compose_config(config, SourceStore()).raw.get("extensions", [])
    if not isinstance(patterns, list) or not all(
        isinstance(item, str) for item in patterns
    ):
        raise CliError("Expected a list of extension sources.")
    snapshots: list[_Snapshot] = []
    for pattern in patterns:
        if not pattern.startswith("package:"):
            continue
        if pattern in REMOVED_PACK_SOURCES:
            raise CliError(
                f"Smelt no longer ships {pattern}. Run smelt config migrate to review its removal."
            )
        source = pack_source(pattern)
        if source is None:
            raise CliError(f"Invalid package source {pattern}")
        if any(item.path == config.parent / source.path for item in snapshots):
            raise CliError(f"Duplicate package source for {source.name}")
        snapshots.append(_snapshot(config.parent, source))
    if snapshots:
        result = request(
            "--internal-project-rules",
            {
                "manifests": [
                    (item.path.name, item.content.decode("utf-8")) for item in snapshots
                ],
            },
        )
        if error := result.get("error"):
            raise CliError(str(error))
    return snapshots


def _snapshot(root: Path, source: PackSource) -> _Snapshot:
    path = root / source.path
    if path.resolve() != path:
        raise CliError(f"Refusing to follow a link at {source.path}")
    try:
        text = _installed(source).read_text(encoding="utf-8")
        original = path.read_bytes() if path.exists() else None
        _validate_namespace(text, source)
        if original is not None:
            _validate_namespace(original.decode("utf-8"), source)
    except (OSError, ValueError) as error:
        raise CliError(f"Cannot read {source.path}: {error}") from error
    return _Snapshot(path, original, text.encode("utf-8"))


def _validate_namespace(text: str, source: PackSource) -> None:
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("namespace") != source.name:
        raise CliError(f"Expected namespace {source.name} for {source.path}")


def _installed(source: PackSource) -> Path:
    if source.distribution == "smelt-cli":
        return Path(__file__).parents[2] / "packs" / f"{source.name}.json"
    try:
        package = distribution(source.distribution)
    except PackageNotFoundError as error:
        raise CliError(
            f"Install {source.distribution} before syncing its rules."
        ) from error
    matches = []
    for file in package.files or ():
        if ".." in file.parts or file.is_absolute():
            continue
        if file.parts[-2:] == ("smelt", f"{source.name}.json"):
            matches.append(file)
    if len(matches) != 1:
        raise CliError(
            f"Expected one smelt/{source.name}.json in {source.distribution}"
        )
    return Path(str(package.locate_file(matches[0])))
