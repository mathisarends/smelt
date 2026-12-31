from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pytest

from smelt.config.locations import raw_config
from smelt.engine.config_migration import migrated_config, review_migration
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

_HEAD = "version: 5\nproject: {root_packages: [app]}\n"
_CURRENT_HEAD = "version: 6\nproject: {root_packages: [app]}\n"


def _migrate(tmp_path: Path, files: dict[str, str]) -> dict[str, str]:
    policies = {name: textwrap.dedent(text) for name, text in files.items()}
    root = write_project(tmp_path, {"app/__init__.py": "", **policies})
    path = root / "smelt.yml"
    migrated = migrated_config(path)
    review_migration(path, migrated)
    return {
        file.relative_to(root).as_posix(): entry.after.removeprefix(_CURRENT_HEAD)
        for file, entry in migrated.items()
    }


def test_comments_on_the_paths_become_the_reason(tmp_path: Path) -> None:
    after = _migrate(
        tmp_path,
        {
            "smelt.yml": _HEAD
            + textwrap.dedent(
                """\
                tests:
                  layout: mirror
                  mirror_exclude:
                    # A browser run spans the application.
                    - tests/e2e/**
                    - tests/smoke/**  # So does the smoke test.
                  # Domain tests use real values.
                  forbidden_mock_paths: [tests/domain/**]
                """
            )
        },
    )

    assert after["smelt.yml"] == textwrap.dedent(
        """\
        tests:
          layout: mirror
          # Domain tests use real values.
          forbidden_mock_paths: [tests/domain/**]
        ignore:
          - rule: tests/misplaced-test
            paths:
              - tests/e2e/**
              - tests/smoke/**
            reason: A browser run spans the application. So does the smoke test.
        """
    )


@pytest.mark.parametrize(
    ("above", "kept"),
    [
        pytest.param("  layout: mirror\n", "  layout: mirror\n", id="after-a-value"),
        pytest.param(
            "  layout: mirror  # Decided.\n",
            "  layout: mirror  # Decided.\n",
            id="after-an-inline-comment",
        ),
        pytest.param(
            "  layout: mirror\n  # A note.\n\n",
            "  layout: mirror\n  # A note.\n",
            id="after-another-comment",
        ),
        pytest.param("", "", id="first-key"),
    ],
)
def test_a_comment_above_the_key_becomes_the_reason(
    tmp_path: Path, above: str, kept: str
) -> None:
    after = _migrate(
        tmp_path,
        {
            "smelt.yml": f"{_HEAD}tests:\n{above}"
            "  # A browser run spans the application.\n"
            "  mirror_exclude: [tests/e2e/**]\n"
            "  # Real values only.\n"
            "  forbidden_mock_paths: [tests/domain/**]\n"
        },
    )

    assert after["smelt.yml"] == (
        f"tests:\n{kept}"
        "  # Real values only.\n"
        "  forbidden_mock_paths: [tests/domain/**]\n"
        "ignore:\n"
        "  - rule: tests/misplaced-test\n"
        "    paths:\n"
        "      - tests/e2e/**\n"
        "    reason: A browser run spans the application.\n"
    )


def test_a_list_without_comments_asks_for_a_reason(tmp_path: Path) -> None:
    after = _migrate(
        tmp_path,
        {
            "smelt.yml": _HEAD
            + textwrap.dedent(
                """\
                tests: {layout: mirror, mirror_exclude: [tests/e2e/**]}
                ignore:
                  - rule: layout/file-name-convention
                    paths: [app/x.py]
                    reason: A tool needs this name.
                """
            )
        },
    )

    assert after["smelt.yml"] == textwrap.dedent(
        """\
        tests: {layout: mirror}
        ignore:
          - rule: tests/misplaced-test
            paths:
              - tests/e2e/**
            reason: Moved from tests.mirror_exclude, which took no reason.
          - rule: layout/file-name-convention
            paths: [app/x.py]
            reason: A tool needs this name.
        """
    )


def test_the_entry_joins_the_ignore_list_that_applies(tmp_path: Path) -> None:
    after = _migrate(
        tmp_path,
        {
            "base.yml": "tests: {layout: mirror, mirror_exclude: [tests/e2e/**]}\n",
            "smelt.yml": "extends: base.yml\n"
            + _HEAD
            + textwrap.dedent(
                """\
                ignore:
                  - rule: layout/file-name-convention
                    paths: [app/x.py]
                    reason: A tool needs this name.
                """
            ),
        },
    )

    assert "tests/e2e/**" in after["base.yml"]
    assert "tests/e2e/**" in after["smelt.yml"]


def test_local_paths_stay_out_of_a_shared_ignore_list(tmp_path: Path) -> None:
    shared = (
        "ignore:\n"
        "  - rule: layout/file-name-convention\n"
        "    paths: [app/x.py]\n"
        "    reason: A tool needs this name.\n"
    )
    common = "extends: base.yml\n" + _HEAD
    root = write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "base.yml": shared,
            "smelt.yml": common
            + "tests: {layout: mirror, mirror_exclude: [tests/e2e/**]}\n",
            "sibling.yml": common,
        },
    )
    path = root / "smelt.yml"
    sibling = root / "sibling.yml"
    before = raw_config(sibling)
    files = migrated_config(path)
    review_migration(path, files)
    for file, entry in files.items():
        file.write_bytes(entry.content)

    assert (root / "base.yml").read_text(encoding="utf-8") == shared
    assert raw_config(sibling) == before
    assert "tests/e2e/**" in files[path].after
    assert "app/x.py" in files[path].after


def test_empty_override_cancels_only_the_inherited_mirror_paths(tmp_path: Path) -> None:
    after = _migrate(
        tmp_path,
        {
            "base.yml": (
                "tests: {layout: mirror, mirror_exclude: [tests/e2e/**]}\n"
                "ignore:\n"
                "  - rule: layout/file-name-convention\n"
                "    paths: [app/x.py]\n"
                "    reason: A tool needs this name.\n"
            ),
            "smelt.yml": "extends: base.yml\n"
            + _HEAD
            + "tests: {mirror_exclude: []}\n",
        },
    )

    assert "tests/e2e/**" in after["base.yml"]
    assert "tests/e2e/**" not in after["smelt.yml"]
    assert "app/x.py" in after["smelt.yml"]


@pytest.mark.parametrize(
    "bases",
    [
        pytest.param("[tests.yml, style.yml]", id="tests-first"),
        pytest.param("[style.yml, tests.yml]", id="style-first"),
    ],
)
def test_independent_bases_combine_only_in_the_project(
    tmp_path: Path, bases: str
) -> None:
    after = _migrate(
        tmp_path,
        {
            "tests.yml": "tests: {layout: mirror, mirror_exclude: [tests/e2e/**]}\n",
            "style.yml": (
                "ignore:\n"
                "  - rule: layout/file-name-convention\n"
                "    paths: [app/x.py]\n"
                "    reason: A tool needs this name.\n"
            ),
            "smelt.yml": f"extends: {bases}\n" + _HEAD,
        },
    )

    assert "app/x.py" not in after["tests.yml"]
    assert "tests/e2e/**" not in after["style.yml"]
    assert "tests/e2e/**" in after["smelt.yml"]
    assert "app/x.py" in after["smelt.yml"]


def test_an_empty_list_leaves_no_entry(tmp_path: Path) -> None:
    after = _migrate(
        tmp_path,
        {"smelt.yml": _HEAD + "tests: {layout: mirror, mirror_exclude: []}\n"},
    )

    assert after["smelt.yml"] == "tests: {layout: mirror}\n"
