from __future__ import annotations

import hashlib
import json
from importlib.resources import files
from typing import TYPE_CHECKING

from smelt import __version__
from smelt.analysis.native import executable_sha256
from smelt.cli.support import EXIT_OK, Console

if TYPE_CHECKING:
    import argparse
    from pathlib import Path


def version(args: argparse.Namespace, console: Console, cwd: Path) -> int:
    del cwd
    bundled = files("smelt")
    policy = bundled.joinpath("policy", "base.yml").read_text(encoding="utf-8")
    catalog = bundled.joinpath("rules", "catalog.json").read_text(encoding="utf-8")
    info = {
        "version": __version__,
        "native_sha256": executable_sha256(),
        "policy_sha256": hashlib.sha256(policy.encode()).hexdigest(),
        "catalog_sha256": hashlib.sha256(catalog.encode()).hexdigest(),
    }
    if args.format == "json":
        console.print(json.dumps(info, indent=2))
    else:
        console.print(f"smelt {__version__}")
        console.print(f"Native executable SHA-256  {info['native_sha256']}")
        console.print(f"Bundled policy SHA-256     {info['policy_sha256']}")
        console.print(f"Rule catalog SHA-256       {info['catalog_sha256']}")
    return EXIT_OK
