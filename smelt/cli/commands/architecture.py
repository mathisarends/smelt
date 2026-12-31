from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.cli.file_replacement import replace_file
from smelt.cli.style_files import settings_directory
from smelt.cli.support import EXIT_OK, CliError, Console, load_project_config
from smelt.engine.architecture_init import ARCHITECTURE_FILE, extract_architecture

if TYPE_CHECKING:
    import argparse
    from pathlib import Path


def architecture_init(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    loaded = load_project_config(args.config, cwd)
    directory = settings_directory(loaded.root)
    target = loaded.root / ARCHITECTURE_FILE
    if target.exists() or target.is_symlink() or target.is_junction():
        raise CliError(
            f"{ARCHITECTURE_FILE} already exists. Edit the project file directly."
        )
    project, draft = extract_architecture(loaded)
    directory.mkdir(exist_ok=True)
    with target.open("xb") as file:
        file.write(draft)
    try:
        replace_file(project.path, project.original, project.content)
    except (OSError, CliError):
        if target.read_bytes() == draft:
            target.unlink()
        raise
    console.print(f"Wrote {ARCHITECTURE_FILE} and added it to {project.path.name}.")
    console.print("Run `smelt architecture show` to review your settings.")
    return EXIT_OK
