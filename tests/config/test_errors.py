from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config.errors import (
    UPGRADE_GUIDE_URL,
    ConfigError,
    ConfigIssue,
    did_you_mean,
    format_loc,
)

if TYPE_CHECKING:
    from pathlib import Path


class TestConfigError:
    def test_lists_every_issue_below_the_declaring_file(self) -> None:
        error = ConfigError(
            [
                ConfigIssue("rules", "unknown rule"),
                ConfigIssue("", "no packages", "base.yml"),
            ],
            "smelt.yml",
        )

        assert str(error).splitlines() == [
            "invalid configuration in smelt.yml",
            "  rules: unknown rule",
            "  base.yml: no packages",
        ]

    def test_names_the_upgrade_guide_once(self) -> None:
        error = ConfigError(
            [
                ConfigIssue("version", f"unsupported (see {UPGRADE_GUIDE_URL})"),
                ConfigIssue("tests", f"moved; see {UPGRADE_GUIDE_URL}"),
            ]
        )

        assert str(error).splitlines() == [
            "invalid configuration",
            "  version: unsupported",
            "  tests: moved",
            f"  see {UPGRADE_GUIDE_URL}",
        ]

    def test_names_a_file_all_issues_share_only_in_the_header(
        self, tmp_path: Path
    ) -> None:
        member = str(tmp_path / "libs/core/smelt.yml")
        error = ConfigError(
            [ConfigIssue("rules", "unknown rule", member)],
            str(tmp_path / "smelt.yml"),
        )

        assert str(error.relative_to(tmp_path)).splitlines() == [
            "invalid configuration in libs/core/smelt.yml",
            "  rules: unknown rule",
        ]

    def test_keeps_different_files_apart(self, tmp_path: Path) -> None:
        error = ConfigError(
            [
                ConfigIssue("rules", "unknown rule", str(tmp_path / "base.yml")),
                ConfigIssue("debt", "missing"),
            ],
            str(tmp_path / "smelt.yml"),
        )

        assert str(error.relative_to(tmp_path)).splitlines() == [
            "invalid configuration in smelt.yml",
            "  base.yml: rules: unknown rule",
            "  debt: missing",
        ]


def test_locations_read_like_the_yaml_keys() -> None:
    assert format_loc(("ignore", 1, "paths", 0)) == "ignore[1].paths[0]"


@pytest.mark.parametrize(
    ("value", "hint"),
    [
        ("domian", ' (did you mean "domain"?)'),
        ("app", ' (did you mean "application"?)'),
        ("zzz", ""),
    ],
    ids=["typo", "prefix", "unrelated"],
)
def test_suggests_the_closest_candidate(value: str, hint: str) -> None:
    assert did_you_mean(value, ["domain", "application"]) == hint
