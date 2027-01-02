from __future__ import annotations

from typing import TYPE_CHECKING

from smelt.engine.redundant_settings import review_settings
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


def _redundant(root: Path, file: str = "smelt.yml") -> set[str]:
    found = review_settings((root / "smelt.yml").resolve()).redundant
    locations = found[(root / file).resolve()]
    return {".".join(map(str, location)) for location in locations}


def test_an_entry_that_repeats_the_base_is_redundant(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
                version: 5
                rules:
                  idioms/forbidden-broad-suppress: on
                  modeling/duplicate-class-name: on
                  modeling/prefer-error-name: on
                """,
            "smelt.yml": """\
                version: 5
                extends: [base.yml]
                project: {source_roots: [.], root_packages: [app]}
                rules:
                  idioms/forbidden-broad-suppress: on
                  modeling/duplicate-class-name: on
                  modeling/prefer-error-name: {state: on, reason: Kept.}
                  tests/missing-case-id: on
                """,
        },
    )
    assert _redundant(tmp_path) == {
        "rules.idioms/forbidden-broad-suppress",
        "rules.modeling/duplicate-class-name",
    }


def test_a_part_is_redundant_if_the_rest_stays_valid(tmp_path: Path) -> None:
    limit = "complexity/excess-positional-parameters"
    write_project(
        tmp_path,
        {
            "base.yml": f"""\
                version: 5
                rules:
                  {limit}: {{state: on, max: 3}}
                  complexity/excess-boolean-terms: {{state: on, max: 5}}
                """,
            "smelt.yml": f"""\
                version: 5
                extends: [base.yml]
                project: {{root_packages: [app]}}
                rules:
                  {limit}: {{state: on, max: 20}}
                  complexity/excess-boolean-terms: {{state: on, max: 5}}
                """,
        },
    )
    assert _redundant(tmp_path) == {
        f"rules.{limit}.state",
        "rules.complexity/excess-boolean-terms",
    }


def test_a_family_in_the_same_file_counts_as_inherited(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
                version: 5
                rules:
                  modeling/anonymous-dict-return: on
                  modeling/duplicate-class-name: on
                  modeling/prefer-error-name: on
                  tests/missing-case-id: on
                """,
            "smelt.yml": """\
                version: 5
                extends: [base.yml]
                project: {root_packages: [app]}
                rules:
                  modeling: off
                  modeling/duplicate-class-name: on
                  modeling/prefer-error-name: off
                  tests: off
                """,
        },
    )
    assert _redundant(tmp_path) == {
        "rules.modeling/prefer-error-name",
    }


def test_the_resolved_value_counts_and_not_the_spelling(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
                version: 5
                style: {imports: absolute, future_annotations: forbid}
                """,
            "smelt.yml": """\
                version: 5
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
                version: 5
                rules: {idioms/prefer-match-type-dispatch: on}
                style: {type_dispatch: {style: match}}
                """,
            "smelt.yml": """\
                version: 5
                extends: [base.yml]
                project: {root_packages: [app]}
                rules: {idioms/prefer-match-type-dispatch: off}
                style: {type_dispatch: {style: allow}}
                """,
        },
    )
    assert _redundant(tmp_path) == set()


def test_a_rule_that_its_declared_scopes_enable_is_redundant(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 6
                project: {root_packages: [app]}
                architecture: {import_graph: {cycles: [modules]}}
                rules:
                  architecture/import-cycle: on
                  architecture/unclassified-module: on
                """,
        },
    )
    assert _redundant(tmp_path) == {"rules.architecture/import-cycle"}


def test_default_scopes_that_enable_their_rule_are_kept(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 6
                project: {root_packages: [app]}
                architecture: {import_graph: {cycles: [features, layers, siblings]}}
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
                version: 5
                project: {workspace: uv}
                rules:
                  idioms/forbidden-broad-suppress: on
                  modeling/duplicate-class-name: on
                """,
            "members/api/pyproject.toml": '[project]\nname = "api"\n',
            "members/api/api/__init__.py": "",
            "members/api/smelt.yml": """\
                rules:
                  idioms/forbidden-broad-suppress: on
                  modeling/duplicate-class-name: on
                """,
        },
    )
    assert _redundant(tmp_path) == set()
    assert _redundant(tmp_path, "members/api/smelt.yml") == {
        "rules.idioms/forbidden-broad-suppress",
        "rules.modeling/duplicate-class-name",
    }
