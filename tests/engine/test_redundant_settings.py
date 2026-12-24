from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.engine.redundant_settings import redundant_settings
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


def _redundant(root: Path, file: str = "smelt.yml") -> set[str]:
    found = redundant_settings((root / "smelt.yml").resolve())
    locations = found[(root / file).resolve()]
    return {".".join(map(str, location)) for location in locations}


def test_an_entry_that_repeats_the_base_is_redundant(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
                version: 4
                rules:
                  idioms/forbidden-broad-suppress: error
                  modeling/duplicate-class-name: error
                  modeling/prefer-error-name: error
                """,
            "smelt.yml": """\
                version: 4
                extends: [base.yml]
                project: {source_roots: [.], root_packages: [app]}
                rules:
                  idioms/forbidden-broad-suppress: error
                  modeling/duplicate-class-name: warning
                  modeling/prefer-error-name: {severity: error, reason: Kept.}
                  tests/missing-case-id: error
                """,
        },
    )
    assert _redundant(tmp_path) == {"rules.idioms/forbidden-broad-suppress"}


def test_a_part_is_redundant_if_the_rest_stays_valid(tmp_path: Path) -> None:
    limit = "complexity/excess-positional-parameters"
    write_project(
        tmp_path,
        {
            "base.yml": f"""\
                version: 4
                rules:
                  {limit}: {{severity: error, max: 3}}
                  complexity/excess-boolean-terms: {{severity: error, max: 5}}
                """,
            "smelt.yml": f"""\
                version: 4
                extends: [base.yml]
                project: {{root_packages: [app]}}
                rules:
                  {limit}: {{severity: error, max: 20}}
                  complexity/excess-boolean-terms: {{severity: warning, max: 5}}
                """,
        },
    )
    assert _redundant(tmp_path) == {f"rules.{limit}.severity"}


def test_a_family_in_the_same_file_counts_as_inherited(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
                version: 4
                rules:
                  modeling/anonymous-dict-return: error
                  modeling/duplicate-class-name: error
                  modeling/prefer-error-name: error
                  tests/missing-case-id: error
                """,
            "smelt.yml": """\
                version: 4
                extends: [base.yml]
                project: {root_packages: [app]}
                rules:
                  modeling: warning
                  modeling/duplicate-class-name: error
                  modeling/prefer-error-name: warning
                  tests: error
                """,
        },
    )
    assert _redundant(tmp_path) == {
        "rules.modeling/prefer-error-name",
        "rules.tests",
    }


def test_the_resolved_value_counts_and_not_the_spelling(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
                version: 4
                style: {imports: absolute, future_annotations: forbid}
                """,
            "smelt.yml": """\
                version: 4
                extends: [base.yml]
                project: {root_packages: [app]}
                style:
                  imports: {style: absolute}
                  future_annotations: when-needed
                """,
        },
    )
    assert _redundant(tmp_path) == {"style.imports"}


def test_an_entry_that_the_policy_needs_is_kept(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
                version: 4
                rules: {idioms/prefer-match-type-dispatch: error}
                style: {type_dispatch: {style: match}}
                """,
            "smelt.yml": """\
                version: 4
                extends: [base.yml]
                project: {root_packages: [app]}
                rules: {idioms/prefer-match-type-dispatch: off}
                style: {type_dispatch: {style: allow}}
                """,
        },
    )
    assert _redundant(tmp_path) == set()


def test_a_member_entry_that_repeats_the_root_is_redundant(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["members/*"]\n',
            "smelt.yml": """\
                version: 4
                project: {workspace: uv}
                rules:
                  idioms/forbidden-broad-suppress: error
                  modeling/duplicate-class-name: warning
                """,
            "members/api/pyproject.toml": '[project]\nname = "api"\n',
            "members/api/api/__init__.py": "",
            "members/api/smelt.yml": """\
                rules:
                  idioms/forbidden-broad-suppress: error
                  modeling/duplicate-class-name: error
                """,
        },
    )
    assert _redundant(tmp_path) == set()
    assert _redundant(tmp_path, "members/api/smelt.yml") == {
        "rules.idioms/forbidden-broad-suppress"
    }
