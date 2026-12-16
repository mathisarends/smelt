from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.config.errors import UPGRADE_GUIDE_URL
from smelt.rules.renames import migration_catalog, removal_catalog, retired_hint
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from pathlib import Path

CODES = {
    "modeling/forbidden-class-affix": "modeling/forbidden-class-affix",
}


@pytest.mark.parametrize(
    ("key", "hint"),
    [
        (
            "no-base-class-prefix",
            '; renamed to "modeling/forbidden-class-affix"; run `smelt config migrate` '
            f"(see {UPGRADE_GUIDE_URL})",
        ),
        (
            "SMT326",
            '; renamed to "modeling/forbidden-class-affix"; run `smelt config migrate` '
            f"(see {UPGRADE_GUIDE_URL})",
        ),
        (
            "information-hiding",
            '; renamed to "visibility/prefer-private-symbol"; run `smelt config migrate` '
            f"(see {UPGRADE_GUIDE_URL})",
        ),
        ("modeling/forbidden-class-affix", ""),
        (
            "modeling/forbidden-base-class-affix",
            '; renamed to "modeling/forbidden-class-affix"; run `smelt config migrate` '
            f"(see {UPGRADE_GUIDE_URL})",
        ),
    ],
)
def test_retired_hint_points_to_the_replacement(key: str, hint: str) -> None:
    assert retired_hint(key, CODES) == hint


@pytest.mark.parametrize(
    "key",
    [
        "layout/missing-interface-docstring",
        "idioms/missing-interface-docstring",
        "missing-interface-docstring",
        "IDM005",
        "SMT348",
    ],
)
def test_a_removed_rule_has_no_replacement(key: str) -> None:
    assert retired_hint(key, CODES) == (
        "; removed because Smelt no longer requires docstrings. Delete the "
        f"selector, or run `smelt config migrate` (see {UPGRADE_GUIDE_URL})"
    )
    assert key not in migration_catalog()
    assert removal_catalog()[key] == "Smelt no longer requires docstrings"


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        (
            "rules: {layout/missing-interface-docstring: warning}",
            'unknown rule "layout/missing-interface-docstring"; removed because '
            "Smelt no longer requires docstrings",
        ),
        (
            "ignore: [{rule: IDM005, paths: [app/__init__.py], reason: Legacy.}]",
            'unknown rule "IDM005"; removed because Smelt no longer requires docstrings',
        ),
        (
            "rules: {private-symbol-import: warning}",
            'unknown rule "private-symbol-import"; renamed to '
            '"visibility/foreign-private-access"',
        ),
        (
            "rules: {SMT366: hint}",
            'unknown rule "SMT366"; renamed to "complexity/inline-call-argument"',
        ),
    ],
)
def test_retired_rule_configuration_explains_the_migration(
    tmp_path: Path, setting: str, message: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject: {{root_packages: [app]}}\n{setting}\n",
            "app/__init__.py": "",
        },
    )

    with pytest.raises(ConfigError, match=message):
        check(tmp_path)
