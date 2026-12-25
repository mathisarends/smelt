from __future__ import annotations

import tempfile
from contextlib import contextmanager
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING

from smelt.analysis.errors import AnalysisError

from .changes import read_blobs
from .git_source import GitSourceStore

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .staged import StagedProject

_BATCH_SIZE = 64


@contextmanager
def index_snapshot(staged: StagedProject) -> Iterator[Path]:
    store = staged.loaded.source
    if not isinstance(store, GitSourceStore):
        raise AnalysisError("Verification needs a captured Git index.")
    with tempfile.TemporaryDirectory(prefix="smelt-verify-") as directory:
        temporary = Path(directory)
        root = temporary.resolve()
        (root / ".git").mkdir()
        for batch in batched(store.blobs.items(), _BATCH_SIZE):
            identifiers = list(dict.fromkeys(oid for _, oid in batch))
            contents = read_blobs(store.repository, identifiers)
            for name, oid in batch:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as file:
                    file.write(contents[oid])
        yield root
