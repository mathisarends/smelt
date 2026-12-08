"""What an ``extends`` entry names: a local file or a file of an installed package."""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

_PACKAGE_FILE = re.compile(
    r"pkg:(?P<package>[A-Za-z_][A-Za-z0-9_]*)/(?P<file>[^/\\]+(?:/[^/\\]+)*)"
)
_RELATIVE_SEGMENTS = frozenset({".", ".."})


@dataclass(frozen=True, slots=True)
class PackageFile:
    """A file inside an installed top-level package, as ``pkg:<package>/<file>``."""

    package: str
    file: str

    def locate(self) -> Path | None:
        """The file in the first import search path entry that holds it.

        Nothing is imported, so a package needs no initializer and its code
        never runs. Import hooks are not consulted.
        """
        for entry in sys.path:
            candidate = Path(entry) / self.package / self.file
            if candidate.is_file():
                return candidate.resolve()
        return None


def is_package_reference(entry: str) -> bool:
    """Whether ``entry`` is written as a package reference, valid or not."""
    return entry.startswith("pkg:")


def package_file(entry: str) -> PackageFile | None:
    """The package file ``entry`` names; None unless it is a valid reference."""
    match = _PACKAGE_FILE.fullmatch(entry)
    if match is None or _RELATIVE_SEGMENTS.intersection(match["file"].split("/")):
        return None
    return PackageFile(match["package"], match["file"])
