import tempfile
from pathlib import Path

from .support import CliError


def replace_file(path: Path, original: bytes, replacement: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        temporary.write_bytes(replacement)
        temporary.chmod(path.stat().st_mode)
        if path.read_bytes() != original:
            raise CliError(
                f"{path.name} changed in the meantime; run the command again",
                kind="config",
            )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
