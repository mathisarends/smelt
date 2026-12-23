from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.context import AnalysisContext
from smelt.config import load_config
from smelt.engine.policy_briefs import (
    PolicyOrigin,
    RuleDetail,
    StyleOption,
    layer_assignment,
    policy_source,
    rule_brief,
    style_brief,
)
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.config.loader import LoadedConfig

POSITIONAL = "complexity/excess-positional-parameters"
POLICY = f"""\
version: 3
project: {{root_packages: [app]}}
overrides:
  api:
    match: app.api
    rules:
      {POSITIONAL}: {{max: 2, reason: Handlers take named input.}}
rules:
  {POSITIONAL}: {{severity: warning, max: 3}}
style:
  private_modules: forbid
"""


@pytest.fixture
def project(tmp_path: Path) -> tuple[AnalysisContext, LoadedConfig]:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": POLICY,
            "app/__init__.py": "",
            "app/a.py": "",
            "app/api/__init__.py": "",
            "app/api/h.py": "",
        },
    )
    loaded = load_config(root / "smelt.yml")
    return AnalysisContext(root, loaded.config), loaded


class TestStyleBrief:
    def test_a_limit_is_read_from_its_rule_entry(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        ctx, loaded = project

        brief = style_brief(ctx, "app.a", loaded)

        assert brief["max_positional_parameters"] == StyleOption(
            3, PolicyOrigin(f"rules.{POSITIONAL}.max", "smelt.yml")
        )

    def test_an_override_names_its_key_and_reason(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        ctx, loaded = project

        brief = style_brief(ctx, "app.api.h", loaded)

        assert brief["max_positional_parameters"] == StyleOption(
            2,
            PolicyOrigin(
                f"overrides.api.rules.{POSITIONAL}.max",
                "smelt.yml",
                "Handlers take named input.",
            ),
        )

    def test_a_style_option_names_its_key(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        ctx, loaded = project

        brief = style_brief(ctx, "app.a", loaded)

        assert brief["private_modules"].origin.key == "style.private_modules"


class TestRuleBrief:
    def _brief(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> tuple[dict[str, str], dict[str, RuleDetail]]:
        ctx, loaded = project
        style = style_brief(ctx, "app.a", loaded)
        return rule_brief(ctx, loaded, module="app.a", path="app/a.py", style=style)

    def test_a_rules_entry_names_its_key(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        severities, details = self._brief(project)

        assert severities[POSITIONAL] == "warning"
        assert details[POSITIONAL].to_json() == {
            "severity": "warning",
            "scope": "source",
            "family": "complexity",
            "key": f"rules.{POSITIONAL}",
            "source": "smelt.yml",
            "reason": None,
            "activation": "rules",
        }

    def test_a_declared_policy_names_the_option_that_enabled_its_rule(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        _, details = self._brief(project)

        activation = details["layout/module-name-convention"].activation
        assert activation.mode == "policy"
        assert activation.origin is not None
        assert activation.origin.key == "style.private_modules"

    def test_baseline_rules_say_so(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        _, details = self._brief(project)

        assert details["meta/unused-suppression"].activation.mode == "baseline"

    def test_rules_that_stay_off_have_no_details(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        severities, details = self._brief(project)

        assert severities["complexity/excess-module-imports"] == "off"
        assert "complexity/excess-module-imports" not in details


class TestSources:
    def test_a_module_without_a_layer_binding_has_no_assignment(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        _, loaded = project

        assert layer_assignment(None, loaded, "architecture") is None

    def test_a_key_is_attributed_to_the_file_that_declares_it(
        self, project: tuple[AnalysisContext, LoadedConfig]
    ) -> None:
        _, loaded = project

        assert policy_source(loaded, f"rules.{POSITIONAL}") == "smelt.yml"
