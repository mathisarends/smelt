from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import load_config
from smelt.engine.check import CheckOptions, CheckOutcome, run_check
from tests.helpers import FIXTURES, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config.errors import ConfigIssue
    from smelt.config.models import SmeltConfig

DISHKA_PROVIDER = "from dishka import Provider\nclass P(Provider): pass\n"

DDD_WORKSPACE = {
    "pyproject.toml": '[tool.uv.workspace]\nmembers = ["backend", "libs/*"]\n',
    "backend/src/backend/__init__.py": "",
    "backend/src/backend/main.py": "from backend.app import create_app\n",
    "backend/src/backend/app.py": (
        "from backend.lifespan import lifespan\n"
        "from backend.platform.database.di import DatabaseProvider\n"
    ),
    "backend/src/backend/lifespan.py": "",
    "backend/src/backend/env.py": "",
    "backend/src/backend/helpers.py": "from backend.lifespan import lifespan\n",
    "backend/src/backend/platform/__init__.py": "",
    "backend/src/backend/platform/database/__init__.py": "",
    "backend/src/backend/platform/database/orm.py": "",
    "backend/src/backend/platform/database/di.py": DISHKA_PROVIDER,
    "backend/src/backend/platform/storage/__init__.py": "",
    "backend/src/backend/platform/storage/di.py": DISHKA_PROVIDER,
    "backend/src/backend/presentation/__init__.py": "",
    "backend/src/backend/presentation/middleware.py": "",
    "backend/src/backend/features/__init__.py": "",
    "backend/src/backend/features/auth/__init__.py": "",
    "backend/src/backend/features/auth/domain/__init__.py": "",
    "backend/src/backend/features/auth/domain/token.py": "",
    "backend/src/backend/features/auth/infrastructure/__init__.py": "",
    "backend/src/backend/features/auth/infrastructure/di.py": DISHKA_PROVIDER,
    "backend/src/backend/features/user/__init__.py": "",
    "backend/src/backend/features/user/domain/__init__.py": "",
    "backend/src/backend/features/user/infrastructure/__init__.py": "",
    "backend/src/backend/features/user/infrastructure/di.py": DISHKA_PROVIDER,
    "backend/tests/backend/features/auth/domain/test_token.py": "",
    "backend/tests/backend/features/auth/domain/test_auth_domain_misc.py": "",
    "libs/agent/src/agent/__init__.py": "",
    "libs/agent/src/agent/tools.py": "",
    "libs/agent/tests/agent/test_tools.py": "",
}


def load_rendered(root: Path, text: str) -> tuple[SmeltConfig, tuple[ConfigIssue, ...]]:
    """Load a rendered starter policy the way smelt reads smelt.yml."""
    write_project(root, {"smelt.yml": text})
    loaded = load_config(root / "smelt.yml")
    return loaded.config, loaded.warnings


@pytest.fixture(scope="module")
def outcome() -> CheckOutcome:
    """A check of the gateway fixture, shared by the tests of one module."""
    return run_check(load_config(FIXTURES / "gateway" / "smelt.yml"), CheckOptions())
