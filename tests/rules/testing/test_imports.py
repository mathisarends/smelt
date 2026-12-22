from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 4\nproject: {root_packages: [app]}\n"
RULE = "tests/forbidden-test-import"


@pytest.mark.parametrize(
    "statement",
    [
        "from tests.test_images import original",
        "from .test_images import original as image",
        "import tests.test_images",
        "from . import test_images",
        "from tests.test_images import original, thumbnail",
        "from tests.test_images import *",
    ],
)
def test_import_points_to_the_other_test_once(tmp_path: Path, statement: str) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "tests/test_images.py": "original = thumbnail = 1",
            "tests/test_models.py": f"import sys\n{statement}\n",
        },
    )
    assert violations(tmp_path) == []
    [finding] = violations(tmp_path, CheckOptions(select=(RULE,)))
    assert (finding.code, finding.path, finding.line) == (
        RULE,
        "tests/test_models.py",
        2,
    )
    assert finding.target_module == "tests.test_images"
    assert finding.fix is None


def test_only_discovered_test_modules_are_targets(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG + f"rules: {{{RULE}: error}}\n",
            "app/test_images.py": "original = 1",
            "tests/conftest.py": "shared = 2",
            "tests/images.py": "from .test_models import Model",
            "tests/test_models.py": """
                from .conftest import shared
                from tests.images import make_image
                from aiohttp.test_utils import TestClient
                from app.test_images import original
                from tests.test_missing import missing
                import tests.test_models
            """,
        },
    )
    assert violations(tmp_path) == []


def test_quality_exclusions_apply_to_the_importer(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG
            + f"rules: {{{RULE}: warning}}\n"
            + "tests: {quality_exclude: ['tests/generated/**']}\n",
            "app/__init__.py": "",
            "tests/generated/images_test.py": "from ..test_models import Model",
            "tests/test_models.py": "class Model: pass",
            "tests/conftest.py": "from .generated.images_test import original",
        },
    )
    [finding] = violations(tmp_path)
    assert finding.path == "tests/conftest.py"
    assert finding.target_module == "tests.generated.images_test"
