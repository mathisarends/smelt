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
    package: str
    file: str

    def locate(self) -> Path | None:
        for entry in sys.path:
            candidate = Path(entry) / self.package / self.file
            if candidate.is_file():
                return candidate.resolve()
        return None


def is_package_reference(entry: str) -> bool:
    return entry.startswith("pkg:")


def package_file(entry: str) -> PackageFile | None:
    match = _PACKAGE_FILE.fullmatch(entry)
    if match is None or _RELATIVE_SEGMENTS.intersection(match["file"].split("/")):
        return None
    return PackageFile(match["package"], match["file"])
