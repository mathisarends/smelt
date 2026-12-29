from __future__ import annotations

import json
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from smelt.analysis.native import request
from smelt.cli.file_replacement import replace_file
from smelt.cli.policy_files import project_config
from smelt.cli.support import EXIT_OK, EXIT_VIOLATIONS, CliError, Console
from smelt.config.composition import compose_config
from smelt.config.extensions import PackSource, pack_source
from smelt.config.source import SourceStore

if TYPE_CHECKING:
    import argparse


class _Snapshot(NamedTuple):
    path: Path
    original: bytes | None
    content: bytes

    def write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.original is None:
            with self.path.open("xb") as file:
                file.write(self.content)
        else:
            replace_file(self.path, self.original, self.content)


def extensions(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    config = project_config(cwd, args.config)
    snapshots = _snapshots(config)
    stale = False
    for snapshot in snapshots:
        name = snapshot.path.relative_to(config.parent).as_posix()
        if (
            snapshot.original is not None
            and snapshot.original.replace(b"\r\n", b"\n") == snapshot.content
        ):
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
                "files": [
                    (item.path.name, item.content.decode("utf-8")) for item in snapshots
                ],
                "layers": [],
                "members": [],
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
