from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.diagnostics.violation import Category, Severity
from smelt.rules.base import GuideTarget, Rule, RuleSet

if TYPE_CHECKING:
    from pathlib import Path


class _RoleFile(Rule):
    name = "layout/role-file"
    code = name
    category = Category.LAYOUT


class _DeepReexport(Rule):
    name = "api/deep-reexport"
    code = name
    category = Category.API
    default_severity = Severity.HINT


@pytest.fixture
def rules() -> RuleSet:
    return RuleSet([_DeepReexport(), _RoleFile()])


class TestRule:
    def test_a_finding_carries_the_metadata_of_its_rule(self) -> None:
        finding = _DeepReexport().violation("reaches too deep", path="app/api.py")

        assert (finding.code, finding.severity, finding.category) == (
            "api/deep-reexport",
            Severity.HINT,
            Category.API,
        )
        assert finding.docs_url is not None
        assert finding.docs_url.endswith("docs/rules/api/deep-reexport.md")

    def test_a_column_places_the_finding_on_a_single_line(self) -> None:
        rule = _RoleFile()

        assert rule.violation("misplaced", line=3, column=5).end_line == 3
        assert rule.violation("misplaced", line=3).end_line is None
        assert rule.violation("misplaced", line=3, column=5, end_line=8).end_line == 8


class TestRuleSet:
    def test_lookup_accepts_only_the_full_name(self, rules: RuleSet) -> None:
        assert rules.lookup(" layout/role-file ") is rules.by_code("layout/role-file")
        assert rules.lookup("role-file") is None

    @pytest.mark.parametrize(
        ("selector", "codes"),
        [
            ("layout", ("layout/role-file",)),
            ("Layout/", ("layout/role-file",)),
            ("layout/role-file", ("layout/role-file",)),
            ("all", ("api/deep-reexport", "layout/role-file")),
            ("modeling", ()),
            ("typo", ()),
        ],
    )
    def test_a_selector_is_a_rule_a_family_or_everything(
        self, rules: RuleSet, selector: str, codes: tuple[str, ...]
    ) -> None:
        assert rules.matching_codes(selector) == codes

    @pytest.mark.parametrize("attribute", ["code", "name"])
    def test_rules_are_unambiguous(self, attribute: str) -> None:
        first, second = _DeepReexport(), _RoleFile()
        setattr(second, attribute, getattr(first, attribute))

        with pytest.raises(ValueError, match=f"duplicate rule {attribute}"):
            RuleSet([first, second])


def test_a_project_wide_guide_has_no_file(tmp_path: Path) -> None:
    assert GuideTarget("").absolute(tmp_path) is None
    assert GuideTarget("app.a", "app/a.py").absolute(tmp_path) == tmp_path / "app/a.py"
