from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from smelt.config.errors import UPGRADE_GUIDE_URL
from smelt.config.models import SmeltConfig
from smelt.config.validation_issues import issues_from_validation

if TYPE_CHECKING:
    from collections.abc import Mapping

PROJECT = {"root_packages": ["app"]}


def _issues(
    raw: Mapping[str, object], *, prefix: tuple[str, ...] = ()
) -> list[tuple[str, str]]:
    with pytest.raises(ValidationError) as caught:
        SmeltConfig.model_validate({"version": 3, "project": PROJECT, **raw})
    return [
        (issue.path, issue.message)
        for issue in issues_from_validation(caught.value, prefix=prefix)
    ]


@pytest.mark.parametrize(
    ("raw", "path", "message"),
    [
        (
            {"architecture": {"wiring": "app.main"}},
            "architecture.wiring",
            "Input should be a valid list",
        ),
        (
            {"architecture": {"layers": ["core"]}},
            "architecture.layers",
            "Input should be a valid dictionary",
        ),
    ],
)
def test_a_wrong_collection_is_named_as_in_yaml(
    raw: Mapping[str, object], path: str, message: str
) -> None:
    assert _issues(raw) == [(path, message)]


class TestUnknownKeys:
    def test_a_misspelled_key_suggests_the_known_one(self) -> None:
        assert _issues({"project": {"root_package": ["app"]}}) == [
            (
                "project.root_package",
                'unknown key "root_package" (did you mean "root_packages"?)',
            )
        ]

    def test_a_retired_key_names_its_successor_and_the_guide(self) -> None:
        assert _issues({"structure": {}}) == [
            (
                "structure",
                "structure was replaced by style and architecture.packages; "
                f"see {UPGRADE_GUIDE_URL}",
            )
        ]

    @pytest.mark.parametrize(
        "modules",
        [
            pytest.param([], id="empty-modules"),
            pytest.param(["tools/rules.py"], id="custom-module"),
        ],
    )
    def test_removed_project_rules_say_what_to_delete(self, modules: list[str]) -> None:
        [(path, message)] = _issues({"plugins": modules})

        assert path == "plugins"
        assert message.startswith(
            "plugins was removed together with project-defined rules"
        )
        assert message.endswith(UPGRADE_GUIDE_URL)

    def test_a_retired_limit_points_to_its_rule_entry(self) -> None:
        [(path, message)] = _issues({"style": {"max_positional_parameters": 3}})

        assert path == "style.max_positional_parameters"
        assert "rules: {complexity/excess-positional-parameters: " in message

    def test_a_removed_switch_names_the_rule_that_replaced_it(self) -> None:
        [(_, message)] = _issues({"tests": {"require_assertions": True}})

        assert message.endswith(
            "this switch was removed: configure rules.tests/missing-outcome-check "
            "with error, warning, hint or off instead"
        )

    def test_an_ordering_switch_points_to_the_ordering_rule(self) -> None:
        [(_, message)] = _issues({"style": {"ordering": {"enabled": True}}})

        assert message.endswith(
            "enable or disable rules.layout/definition-order instead"
        )


class TestLocations:
    def test_rule_severities_are_reported_at_the_rule_key(self) -> None:
        assert _issues({"rules": {"layout/definition-order": "sometimes"}}) == [
            (
                "rules.layout/definition-order",
                "Input should be 'error', 'warning', 'hint', 'on' or 'off', "
                "got 'sometimes'",
            )
        ]

    def test_a_rule_entry_reports_the_field_inside_it(self) -> None:
        [(path, _)] = _issues(
            {"rules": {"layout/definition-order": {"severity": "sometimes"}}}
        )

        assert path == "rules.layout/definition-order.severity"

    def test_allowances_hide_the_union_branch(self) -> None:
        raw = {"architecture": {"cross_feature": {"allow": [{"from": "a.b"}]}}}

        assert _issues(raw) == [
            ("architecture.cross_feature.allow[0].to", "required key is missing")
        ]

    def test_exclusions_hide_the_union_branch(self) -> None:
        raw = {"project": {**PROJECT, "exclude": [{"path": "generated/**"}]}}

        assert _issues(raw) == [
            ("project.exclude[0].reason", "required key is missing")
        ]

    def test_a_prefix_places_issues_inside_a_member(self) -> None:
        [(path, _)] = _issues(
            {"project": {"root_package": ["app"]}}, prefix=("members", "services/api")
        )

        assert path == "members.services/api.project.root_package"
