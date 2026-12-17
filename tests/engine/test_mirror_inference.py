from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.engine.mirror_inference import (
    DEFAULT_MIRROR,
    ROOT_MIRROR,
    MirrorGuess,
    infer_mirror,
)
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

SOURCES = {
    "app/__init__.py": "",
    "app/billing/__init__.py": "",
    "app/billing/invoice.py": "",
}


class TestInferMirror:
    def test_default_pattern(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                **SOURCES,
                "tests/billing/test_invoice.py": "",
                "tests/billing/test_billing.py": "",
                "tests/test_misc.py": "",
            },
        )

        guess = infer_mirror(tmp_path, ["tests"], [tmp_path / "app"])

        assert guess == MirrorGuess(DEFAULT_MIRROR, mirrored=2, total=3)

    def test_root_pattern(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                **SOURCES,
                "tests/__init__.py": "",
                "tests/app/billing/test_invoice.py": "",
            },
        )

        guess = infer_mirror(tmp_path, ["tests"], [tmp_path / "app"])

        assert guess == MirrorGuess(ROOT_MIRROR, mirrored=1, total=1)

    def test_no_mirrored_test(self, tmp_path: Path) -> None:
        write_project(tmp_path, {**SOURCES, "tests/test_scenario.py": ""})

        assert infer_mirror(tmp_path, ["tests"], [tmp_path / "app"]) is None


def _clashes(
    root: Path, files: dict[str, str], *, test_roots: tuple[str, ...] = ("tests",)
) -> tuple[str, ...]:
    write_project(root, {**SOURCES, **files})
    guess = infer_mirror(root, list(test_roots), [root / "app"])
    assert guess is not None
    return guess.name_clashes


class TestNameClashes:
    def test_without_packages_or_importlib(self, tmp_path: Path) -> None:
        files = {
            "tests/billing/test_invoice.py": "",
            "tests/archive/test_invoice.py": "",
        }

        assert _clashes(tmp_path, files) == (
            "tests/archive/test_invoice.py",
            "tests/billing/test_invoice.py",
        )

    def test_test_packages_tell_files_apart(self, tmp_path: Path) -> None:
        files = {
            "tests/__init__.py": "",
            "tests/billing/__init__.py": "",
            "tests/billing/test_invoice.py": "",
            "tests/archive/__init__.py": "",
            "tests/archive/test_invoice.py": "",
        }

        assert _clashes(tmp_path, files) == ()

    def test_importlib_in_the_member_pyproject(self, tmp_path: Path) -> None:
        files = {
            "backend/pyproject.toml": (
                '[tool.pytest.ini_options]\naddopts = ["--import-mode=importlib"]\n'
            ),
            "backend/tests/billing/test_invoice.py": "",
            "backend/tests/archive/test_invoice.py": "",
            "libs/agent/tests/billing/test_invoice.py": "",
            "libs/agent/tests/archive/test_invoice.py": "",
        }

        clashes = _clashes(
            tmp_path, files, test_roots=("backend/tests", "libs/agent/tests")
        )

        assert clashes == (
            "libs/agent/tests/archive/test_invoice.py",
            "libs/agent/tests/billing/test_invoice.py",
        )
