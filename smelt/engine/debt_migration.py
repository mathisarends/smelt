from __future__ import annotations

import json
from typing import TYPE_CHECKING

from smelt.config.workspace import debt_scopes
from smelt.diagnostics.debt import Debt, outdated_violations

from .migrated_files import MigratedFile
from .policy_document import Migration

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config import LoadedConfig


def empty_debt(loaded: LoadedConfig) -> dict[Path, MigratedFile]:
    files: dict[Path, MigratedFile] = {}
    for scope in debt_scopes(loaded.config):
        path = loaded.root / scope.path
        if outdated_violations(path) == []:
            files[path] = MigratedFile(path)
            content = json.dumps(Debt().to_json(), indent=2) + "\n"
            files[path].apply(
                Migration(content, ("Updated the empty baseline to version 3.",))
            )
    return files
