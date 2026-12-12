from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

_CONFIG = "version: 3\nproject: {root_packages: [app]}\n"
_ENABLED = _CONFIG + "rules: {api/foreign-reexport: warning}\n"
_SIBLINGS = {
    "app/__init__.py": "",
    "app/router.py": "router = object()\nprofile_router = object()\n",
    "app/tools.py": "agent_server = object()\n",
    "app/rtc/__init__.py": "",
    "app/rtc/router.py": "router = object()\n",
    "app/assembly/router.py": "router = object()\n",
}


def test_batches_exported_names_from_one_foreign_module(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            **_SIBLINGS,
            "app/assembly/__init__.py": (
                "from ..router import profile_router, router as browser_router, router\n"
                "from .router import router as own_router\n"
                "__all__ = ['browser_router', 'own_router', 'profile_router']\n"
            ),
        },
    )

    assert violations(tmp_path) == []
    found = violations(tmp_path, CheckOptions(select=("api/foreign-reexport",)))
    assert codes_at(found) == [("api/foreign-reexport", "app/assembly/__init__.py", 1)]
    finding = found[0]
    assert finding.expected == {
        "package": "app.assembly",
        "owner": "app.router",
        "names": ["profile_router", "router"],
        "reexport_edges": [
            "app.router.profile_router as profile_router",
            "app.router.router as browser_router",
        ],
    }
    assert finding.target_module == "app.router"
    assert finding.fix is None


@pytest.mark.parametrize(
    ("statement", "owner"),
    [
        (
            "from ..rtc.router import router as rtc_router\n__all__ = ['rtc_router']\n",
            "app.rtc.router",
        ),
        ("from app.tools import agent_server as agent_server\n", "app.tools"),
        ("from .. import tools\n__all__ = ['tools']\n", "app.tools"),
    ],
)
def test_reports_relative_absolute_and_module_reexports(
    tmp_path: Path, statement: str, owner: str
) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": _ENABLED, **_SIBLINGS, "app/assembly/__init__.py": statement},
    )

    found = violations(tmp_path)
    assert codes_at(found) == [("api/foreign-reexport", "app/assembly/__init__.py", 1)]
    assert found[0].target_module == owner


@pytest.mark.parametrize(
    "initializer",
    [
        "from ..tools import agent_server\n",
        "from ..tools import agent_server as _agent_server\n",
        "from ..tools import agent_server\n__all__ = []\n",
        "from ..tools import agent_server\n__all__ = compute_exports()\n",
        "from ..tools import agent_server\n__all__ = ['agent_server']\nfrom .exports import __all__\n",
        "from ..tools import agent_server\n__all__ = ['agent_server']\nagent_server = wrap(agent_server)\n",
        "if enabled:\n    from ..tools import agent_server\n__all__ = ['agent_server']\n",
        "from ..tools import *\n",
        "from .router import router as router\n__all__ = ['router']\n",
        "from pydantic import BaseModel as BaseModel\n",
        "from ...outside import thing as thing\n",
    ],
)
def test_skips_unexported_owned_or_unproven_names(
    tmp_path: Path, initializer: str
) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": _ENABLED, **_SIBLINGS, "app/assembly/__init__.py": initializer},
    )

    assert violations(tmp_path) == []


@pytest.mark.parametrize(
    "architecture",
    [
        "architecture: {composition_root: [app.assembly]}\n",
        "architecture: {wiring: [app.assembly]}\n",
    ],
)
def test_skips_assembly_initializers(tmp_path: Path, architecture: str) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": _ENABLED + architecture,
            **_SIBLINGS,
            "app/assembly/__init__.py": "from ..tools import agent_server\n__all__ = ['agent_server']\n",
        },
    )

    assert violations(tmp_path, CheckOptions(select=("api/foreign-reexport",))) == []
