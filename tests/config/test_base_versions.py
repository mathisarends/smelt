from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt import __version__
from smelt.config import ConfigError
from smelt.config.loader import load_config
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


def _project(root: Path, base: str) -> Path:
    write_project(
        root,
        {
            "policy/base.yml": base,
            "smelt.yml": (
                "version: 3\nextends: [policy/base.yml]\n"
                "project: {root_packages: [app]}\n"
            ),
            "app/__init__.py": "",
        },
    )
    return root / "smelt.yml"


def test_a_base_newer_than_this_release_asks_for_a_newer_smelt(tmp_path: Path) -> None:
    config = _project(tmp_path, "version: 5\n")

    with pytest.raises(ConfigError) as caught:
        load_config(config)

    [issue] = [str(issue) for issue in caught.value.issues]
    assert issue.startswith(
        f"extends: policy/base.yml uses version 5, which smelt {__version__} "
        "cannot read; upgrade smelt-cli;"
    )


@pytest.mark.parametrize(
    "base", [pytest.param("version: 3\n", id="same"), pytest.param("", id="none")]
)
def test_a_base_of_the_current_version_or_without_one_loads(
    tmp_path: Path, base: str
) -> None:
    assert load_config(_project(tmp_path, base)).config.version == 3
