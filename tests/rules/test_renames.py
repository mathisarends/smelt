from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.config.errors import UPGRADE_GUIDE_URL
from smelt.rules.renames import migration_catalog, removal_reason, retired_hint
from tests.helpers import check, write_project

if TYPE_CHECKING:
    from pathlib import Path

REMOVED = "a test file at the mirrored path does not show that the module is tested"
REMOVED_REASON_RULE = "a comment does not make a swallowed error visible"
REMOVED_DOCSTRING_RULE = "a required docstring often only repeats the signature"
REMOVED_CALLABLE_RULE = (
    "a single public method does not show that a class should be callable"
)
REMOVED_SETTINGS_RULE = "defaults in settings classes are fine"
REMOVED_PACK = "Smelt no longer ships the FastAPI and FastAPI Canon packs"
REMOVED_PARAGRAPH_RULE = "splitting a paragraph does not shorten the text"
CODES = {
    "modeling/forbidden-class-affix": "modeling/forbidden-class-affix",
}


def test_moved_rules_suggest_their_pack_only_for_known_selectors() -> None:
    name = "dishka/redundant-provider"
    for selector in (name, "dishka"):
        assert "package:smelt-cli/dishka" in retired_hint(selector, {})
    assert not retired_hint(name, {name: name})
    assert not retired_hint("dishka/redundant-providre", {})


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
            "frameworks/prefer-pydantic-model",
            '; renamed to "pydantic/prefer-model"; run `smelt config migrate` '
            f"(see {UPGRADE_GUIDE_URL})",
        ),
        (
            "pydantic/discriminator-name-convention",
            '; renamed to "modeling/discriminator-name-convention"; run '
            f"`smelt config migrate` (see {UPGRADE_GUIDE_URL})",
        ),
        ("frameworks", "; use dishka or pydantic for the remaining frameworks rules"),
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
    ("key", "reason"),
    [
        ("fastapi/missing-route-contract", REMOVED_PACK),
        ("fastapi/redundant-router-name", REMOVED_PACK),
        ("fastapi-canon/contract-in-router", REMOVED_PACK),
        ("fastapi-canon/prefer-empty-response", REMOVED_PACK),
        ("fastapi-canon/redundant-server-name", REMOVED_PACK),
        ("fastapi-canon/redundant-channel-name", REMOVED_PACK),
        ("frameworks/fastapi-canon-contract-in-router", REMOVED_PACK),
        ("FWK003", REMOVED_PACK),
        ("FWK004", REMOVED_PACK),
        ("tests/missing-mirror-test", REMOVED),
        ("TST012", REMOVED),
        ("tst012", REMOVED),
        ("idioms/missing-broad-except-reason", REMOVED_REASON_RULE),
        ("missing-broad-except-reason", REMOVED_REASON_RULE),
        ("IDM006", REMOVED_REASON_RULE),
        ("SMT350", REMOVED_REASON_RULE),
        ("layout/missing-interface-docstring", REMOVED_DOCSTRING_RULE),
        ("idioms/missing-interface-docstring", REMOVED_DOCSTRING_RULE),
        ("missing-interface-docstring", REMOVED_DOCSTRING_RULE),
        ("IDM005", REMOVED_DOCSTRING_RULE),
        ("SMT348", REMOVED_DOCSTRING_RULE),
        ("idioms/prefer-callable-instance", REMOVED_CALLABLE_RULE),
        ("prefer-callable-instance", REMOVED_CALLABLE_RULE),
        ("IDM003", REMOVED_CALLABLE_RULE),
        ("SMT333", REMOVED_CALLABLE_RULE),
        ("pydantic/forbidden-settings-default", REMOVED_SETTINGS_RULE),
        ("frameworks/forbidden-settings-default", REMOVED_SETTINGS_RULE),
        ("FWK005", REMOVED_SETTINGS_RULE),
        ("docs/excess-paragraph-words", REMOVED_PARAGRAPH_RULE),
    ],
)
def test_a_removed_rule_has_no_replacement(key: str, reason: str) -> None:
    assert retired_hint(key, CODES) == (
        f"; removed because {reason}. Run `smelt config migrate --write` to delete the "
        "selector, or `smelt style sync` for a copy of the House Style "
        f"(see {UPGRADE_GUIDE_URL})"
    )
    assert key not in migration_catalog()
    assert removal_reason(key) == reason


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        (
            "rules: {fastapi/missing-route-contract: on}",
            f'unknown rule "fastapi/missing-route-contract"; removed because {REMOVED_PACK}',
        ),
        (
            "rules: {tests/missing-mirror-test: on}",
            f'unknown rule "tests/missing-mirror-test"; removed because {REMOVED}',
        ),
        (
            "rules: {idioms/missing-broad-except-reason: on}",
            f'unknown rule "idioms/missing-broad-except-reason"; removed because {REMOVED_REASON_RULE}',
        ),
        (
            "rules: {layout/missing-interface-docstring: off}",
            f'unknown rule "layout/missing-interface-docstring"; removed because {REMOVED_DOCSTRING_RULE}',
        ),
        (
            "rules: {idioms/prefer-callable-instance: off}",
            f'unknown rule "idioms/prefer-callable-instance"; removed because {REMOVED_CALLABLE_RULE}',
        ),
        (
            "rules: {pydantic/forbidden-settings-default: off}",
            f'unknown rule "pydantic/forbidden-settings-default"; removed because {REMOVED_SETTINGS_RULE}',
        ),
        (
            "rules: {docs/excess-paragraph-words: {max: 75}}",
            f'unknown rule "docs/excess-paragraph-words"; removed because {REMOVED_PARAGRAPH_RULE}',
        ),
        (
            "ignore: [{rule: TST012, paths: [app/__init__.py], reason: Legacy.}]",
            f'unknown rule "TST012"; removed because {REMOVED}',
        ),
        (
            "rules: {private-symbol-import: on}",
            'unknown rule "private-symbol-import"; renamed to '
            '"visibility/foreign-private-access"',
        ),
        (
            "rules: {SMT366: on}",
            'unknown rule "SMT366"; split into complexity/inline-aggregate-argument',
        ),
        (
            "rules: {complexity/inline-call-argument: off}",
            'unknown rule "complexity/inline-call-argument"; split into complexity/inline-aggregate-argument',
        ),
    ],
)
def test_retired_rule_configuration_explains_the_migration(
    tmp_path: Path, setting: str, message: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 5\nproject: {{root_packages: [app]}}\n{setting}\n",
            "app/__init__.py": "",
        },
    )

    with pytest.raises(ConfigError, match=message):
        check(tmp_path)
