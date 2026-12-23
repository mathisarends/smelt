from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.context import AnalysisContext
from smelt.config import load_config
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("spec", "minimum"),
    [
        (">=3.14", (3, 14)),
        (">=3.12,<4", (3, 12)),
        (">3.13", (3, 13)),
        (">=3.14.2,!=3.14.3", (3, 14)),
        ("==3.*", (3, 0)),
        ("<4", None),
        ("not a constraint", None),
        (">=3.14rc1", None),
        ("===custom", None),
    ],
)
def test_validated_lower_bounds(
    tmp_path: Path, spec: str, minimum: tuple[int, int] | None
) -> None:
    ctx = _context(tmp_path)
    write_project(
        tmp_path, {"pyproject.toml": f'[project]\nrequires-python = "{spec}"\n'}
    )

    target = ctx.resolve_python_target(tmp_path / "app/main.py")

    assert target.minimum == minimum
    assert target.source == "pyproject.toml"


def _context(tmp_path: Path, project: str = "") -> AnalysisContext:
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject:\n  root_packages: [app]\n{project}",
            "app/main.py": "",
        },
    )
    return AnalysisContext(tmp_path, load_config(tmp_path / "smelt.yml").config)


def test_dependency_floor_uses_the_unconditional_member_requirement(
    tmp_path: Path,
) -> None:
    ctx = _context(tmp_path)
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[project]\ndependencies = ["pydantic>=2.9"]\n',
            "member/pyproject.toml": (
                '[project]\ndependencies = ["Pydantic>=2.10,<3", '
                "\"httpx>=0.28; python_version >= '3.13'\"]\n"
            ),
        },
    )
    resolver = ctx.resolve_python_target
    member = resolver.dependency_floor("member/pyproject.toml", "pydantic")

    assert member is not None
    assert member.at_least("2.10")
    assert not member.at_least("2.11")
    assert resolver.dependency_floor("member/pyproject.toml", "httpx") is None


def test_unknown_does_not_infer_running_interpreter_or_pin(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    write_project(tmp_path, {".python-version": "3.14\n"})

    assert ctx.resolve_python_target(tmp_path / "app/main.py").minimum is None


def test_explicit_minimum_overrides_metadata(tmp_path: Path) -> None:
    ctx = _context(tmp_path, '  python_version: "3.13"\n')
    write_project(
        tmp_path, {"pyproject.toml": '[project]\nrequires-python = ">=3.14"\n'}
    )

    target = ctx.resolve_python_target(tmp_path / "app/main.py")

    assert target.minimum == (3, 13)
    assert target.source == "project.python_version"


@pytest.mark.parametrize("root_first", [True, False])
def test_nearest_project_owns_runtime_target(tmp_path: Path, root_first: bool) -> None:
    ctx = _context(tmp_path)
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[project]\nrequires-python = ">=3.14"\n',
            "member/pyproject.toml": '[project]\nrequires-python = ">=3.12"\n',
        },
    )
    initial_minimum = ctx.resolve_python_target().minimum if root_first else None

    target = ctx.resolve_python_target(tmp_path / "member/src/client/api.py")

    assert initial_minimum == ((3, 14) if root_first else None)
    assert target.minimum == (3, 12)
    assert target.source == "member/pyproject.toml"
    assert ctx.resolve_python_target().minimum == (3, 14)


@pytest.mark.parametrize(
    "metadata",
    [
        "broken = [",
        '[project]\nname = "independent"\n',
        '[project]\nrequires-python = "invalid"\n',
    ],
)
def test_uncertain_member_does_not_inherit_root_minimum(
    tmp_path: Path, metadata: str
) -> None:
    ctx = _context(tmp_path)
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[project]\nrequires-python = ">=3.14"\n',
            "member/pyproject.toml": metadata,
        },
    )

    target = ctx.resolve_python_target(tmp_path / "member/code.py")

    assert target.minimum is None
    assert target.uncertainty is not None


def test_external_source_root_uses_its_own_metadata(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "policy/smelt.yml": "version: 3\nproject: {root_packages: [app], source_roots: [../member/src]}\n",
            "policy/pyproject.toml": '[project]\nrequires-python = ">=3.14"\n',
            "member/pyproject.toml": '[project]\nrequires-python = ">=3.12"\n',
            "member/src/app/module.py": "",
        },
    )
    ctx = AnalysisContext(
        tmp_path / "policy", load_config(tmp_path / "policy/smelt.yml").config
    )

    target = ctx.resolve_python_target(tmp_path / "policy/../member/src/app/planned.py")

    assert target.minimum == (3, 12)


def test_tool_only_metadata_does_not_hide_project_minimum(tmp_path: Path) -> None:
    ctx = _context(tmp_path)
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[project]\nrequires-python = ">=3.14"\n',
            "app/pyproject.toml": "[tool.ruff]\nline-length = 88\n",
        },
    )

    assert ctx.resolve_python_target(tmp_path / "app/main.py").minimum == (3, 14)
