from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.context import AnalysisContext
from smelt.analysis.errors import AnalysisError
from smelt.config import load_config
from smelt.engine.exception_sites import ExceptionSite, exception_sites
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

POLICY = "version: 5\nproject: {root_packages: [app]}\n"
RULE = "layout/definition-order"


def _sites(
    root: Path, files: dict[str, str], *, policy: str = POLICY
) -> list[ExceptionSite]:
    write_project(root, {"smelt.yml": policy, "app/__init__.py": "", **files})
    ctx = AnalysisContext(root, load_config(root / "smelt.yml").config)
    return list(exception_sites(ctx))


class TestExceptionSites:
    def test_a_yaml_ignore_entry_is_located_by_its_index(self, tmp_path: Path) -> None:
        policy = (
            POLICY + f"ignore:\n  - {{rule: {RULE}, paths: [app/a.py], "
            "reason: Generated code.}\n"
        )

        sites = _sites(tmp_path, {"app/a.py": ""}, policy=policy)

        assert sites == [ExceptionSite("ignore[0].rule", RULE, "Generated code.")]

    def test_a_reasoned_inline_directive_has_no_problem(self, tmp_path: Path) -> None:
        source = f"x = 1  # smelt: ignore[{RULE}] -- Generated code.\n"

        sites = _sites(tmp_path, {"app/a.py": source})

        assert sites == [
            ExceptionSite("app/a.py:1", RULE, "Generated code.", inline=True)
        ]

    @pytest.mark.parametrize(
        ("comment", "problem"),
        [
            (
                f"# smelt: ignore-file[{RULE}] -- Generated.",
                "move the file exception to a reasoned YAML ignore entry",
            ),
            (
                f"# smelt: ignore[{RULE}, layout/import-style-convention] -- Both.",
                "name one full rule and give a reason, or use a scoped YAML ignore entry",
            ),
            ("# smelt: ignore -- Everything.", "name one full rule"),
            (f"# smelt: ignore-next[{RULE}]", "add a reason after --"),
        ],
    )
    def test_an_inline_directive_names_what_it_lacks(
        self, tmp_path: Path, comment: str, problem: str
    ) -> None:
        [site] = _sites(tmp_path, {"app/a.py": f"x = 1\n{comment}\n"})

        assert site.location == "app/a.py:2"
        assert site.problem.startswith(problem)

    def test_a_directive_inside_a_string_is_no_exception(self, tmp_path: Path) -> None:
        source = f'TEXT = "# smelt: ignore[{RULE}] -- Not a comment."\n'

        assert _sites(tmp_path, {"app/a.py": source}) == []

    def test_an_untokenizable_file_names_its_path(self, tmp_path: Path) -> None:
        source = f"x = (\n# smelt: ignore[{RULE}] -- Open bracket.\n"

        with pytest.raises(AnalysisError, match=r"app/a\.py"):
            _sites(tmp_path, {"app/a.py": source})
