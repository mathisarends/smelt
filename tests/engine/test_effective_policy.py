from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import yaml

from smelt.config import load_config
from smelt.engine.effective_policy import (
    EffectivePolicy,
    declared_origins,
    effective_policy,
)
from smelt.engine.rules.settings import RuleOrigin, RuleSettings
from smelt.rules.registry import build_rule_set
from tests.helpers import MEMBER_ARCHITECTURES, write_project

if TYPE_CHECKING:
    from pathlib import Path

POSITIONAL = "complexity/excess-positional-parameters"
PRIVATE = "visibility/prefer-private-symbol"
CLEANUP = "tests/inline-cleanup"
DEFAULTS = {
    "architecture/unknown-layer": "on",
    "meta/missing-rule-policy": "on",
    "meta/missing-suppression-reason": "on",
    "meta/redundant-exclusion": "on",
    "meta/uncovered-package-facade": "on",
    "meta/unused-suppression": "on",
}


def _settings(root: Path) -> RuleSettings:
    return RuleSettings(build_rule_set(lazy=True), load_config(root / "smelt.yml"))


def _policy(root: Path, policy: str, base: str = "{}\n") -> EffectivePolicy:
    project = {"smelt.yml": policy, "base.yml": base, "app/__init__.py": ""}
    return effective_policy(_settings(write_project(root, project)))


@pytest.mark.parametrize(
    ("project", "source"),
    [
        ("workspace: uv", "libs/core/src/core/__init__.py"),
        (
            "workspace: uv, source_roots: ['.'], test_roots: [spec]",
            "libs/core/core/__init__.py",
        ),
    ],
)
def test_workspace_export_preserves_member_relative_roots(
    tmp_path: Path, project: str, source: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 5\nproject: {{{project}}}\n",
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]\n',
            "libs/core/pyproject.toml": '[project]\nname = "core"\n',
            "libs/core/smelt.yml": "project: {exclude: [generated]}\n",
            "libs/core/spec/test_core.py": "",
            source: "",
        },
    )
    settings = _settings(root)
    policy = effective_policy(settings)

    base = settings.config.workspace_base
    assert base is not None
    assert base.project.source_roots == settings.config.project.source_roots
    assert base.project.exclude == ()
    assert settings.config.project.exclude == ("libs/core/generated",)
    assert policy.config["project"] == yaml.safe_load("{" + project + "}")
    (root / "smelt.yml").write_text(policy.to_yaml(), encoding="utf-8")
    assert _settings(root).config.project == settings.config.project


def test_filled_in_cycle_scopes_do_not_enable_the_rule_when_read_back(
    tmp_path: Path,
) -> None:
    policy = _policy(tmp_path, "version: 5\nproject: {root_packages: [app]}\n")
    (tmp_path / "smelt.yml").write_text(policy.to_yaml(), encoding="utf-8")

    assert "architecture/import-cycle" not in _rules(
        effective_policy(_settings(tmp_path))
    )


def test_effective_layer_paths_and_optional_imports_are_loadable(
    tmp_path: Path,
) -> None:
    policy = _policy(
        tmp_path,
        "version: 5\nproject: {root_packages: [app]}\n"
        "architecture:\n"
        "  layers: {api: []}\n  root_paths: {api: api}\n"
        "  optional_imports:\n"
        "    default_entries: [app]\n"
        "    extras: {web: {add_entries: [app.api], imports: [fastapi]}}\n",
    )
    (tmp_path / "smelt.yml").write_text(policy.to_yaml(), encoding="utf-8")

    assert effective_policy(_settings(tmp_path)).config == policy.config


def test_layer_origins_distinguish_inferred_paths_and_explicit_settings(
    tmp_path: Path,
) -> None:
    policy = _policy(
        tmp_path,
        "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n"
        "architecture:\n  layers: {api: [core], core: []}\n"
        "  feature_paths: {api: web}\n  third_party: {api: any}\n",
        "architecture:\n  features: app.features\n"
        "  third_party: {core: []}\n  layer_modules: {api: [app.platform]}\n",
    )
    settings = _settings(tmp_path)
    origins = declared_origins(settings.loaded, policy.rule_sources)
    assert "architecture.feature_paths.core" not in origins
    assert origins["architecture.layers.core"].endswith("smelt.yml")
    assert origins["architecture.feature_paths.api"].endswith("smelt.yml")
    assert origins["architecture.third_party.core"].endswith("base.yml")
    assert origins["architecture.third_party.api"].endswith("smelt.yml")
    assert origins["architecture.layer_modules.api"].endswith("base.yml")
    (tmp_path / "smelt.yml").write_text(policy.to_yaml(), encoding="utf-8")
    assert _settings(tmp_path).config.architecture == settings.config.architecture


def test_a_layer_outside_the_features_stays_outside_when_exported(
    tmp_path: Path,
) -> None:
    policy = _policy(
        tmp_path,
        "version: 5\nproject: {root_packages: [app]}\n"
        "architecture:\n  features: app.features\n"
        "  layers: {api: [], events: []}\n  feature_paths: {events: null}\n",
    )
    architecture = _settings(tmp_path).config.architecture

    assert "  feature_paths:\n    events: null\n" in policy.to_yaml()
    (tmp_path / "smelt.yml").write_text(policy.to_yaml(), encoding="utf-8")
    assert _settings(tmp_path).config.architecture == architecture


def _rules(policy: EffectivePolicy) -> dict[str, Any]:
    rules = policy.config["rules"]
    assert isinstance(rules, dict)
    return rules


def test_rules_without_an_entry_are_listed_with_their_source(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        "version: 5\nproject: {root_packages: [app]}\ntests: {layout: mirror}\n",
    )

    assert _rules(policy) == DEFAULTS | {"tests/misplaced-test": "on"}
    assert policy.rule_sources == {
        **dict.fromkeys(DEFAULTS, RuleOrigin("default")),
        "tests/misplaced-test": RuleOrigin("policy", "tests.layout", "smelt.yml"),
    }


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param("architecture/unknown-layer: on", id="default"),
        pytest.param("architecture/unknown-layer: 'on'", id="quoted"),
        pytest.param("tests/misplaced-test: on", id="policy"),
        pytest.param("complexity/unused-definition: on", id="base"),
    ],
)
def test_an_entry_that_repeats_the_inherited_state_changes_nothing(
    tmp_path: Path, entry: str
) -> None:
    base = "rules: {complexity/unused-definition: on}\n"
    policy = (
        "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n"
        "tests: {layout: mirror}\n"
    )

    without = _policy(tmp_path / "without", policy, base)
    repeated = _policy(tmp_path / "repeated", f"{policy}rules: {{{entry}}}\n", base)

    assert repeated == without
    assert repeated.to_yaml() == without.to_yaml()


@pytest.mark.parametrize(
    ("entries", "state", "origin"),
    [
        pytest.param(
            "{}", "on", RuleOrigin("base", f"rules.{PRIVATE}", "base.yml"), id="base"
        ),
        pytest.param(
            f"{{{PRIVATE}: on}}",
            "on",
            RuleOrigin("base", f"rules.{PRIVATE}", "base.yml"),
            id="repeated",
        ),
        pytest.param(
            "{visibility: off}",
            "off",
            RuleOrigin("project", "rules.visibility", "smelt.yml"),
            id="family-disabled",
        ),
        pytest.param(
            f"{{{PRIVATE}: 'off'}}",
            "off",
            RuleOrigin("project", f"rules.{PRIVATE}", "smelt.yml"),
            id="disabled",
        ),
    ],
)
def test_the_file_that_decides_the_state_is_the_source(
    tmp_path: Path, entries: str, *, state: str, origin: RuleOrigin
) -> None:
    policy = _policy(
        tmp_path,
        f"version: 5\nextends: base.yml\nproject: {{root_packages: [app]}}\nrules: {entries}\n",
        f"rules: {{{PRIVATE}: on}}\n",
    )

    assert _rules(policy)[PRIVATE] == state
    assert policy.rule_sources[PRIVATE] == origin


@pytest.mark.parametrize(
    ("inherited", "entry", "source"),
    [
        pytest.param("on", "off", "project", id="scalar"),
        pytest.param("on", "on", "base", id="repeated-scalar"),
        pytest.param(
            "on",
            "{state: on, repeated_cleanup: {min_tests: 2}}",
            "project",
            id="mapping-over-scalar",
        ),
        pytest.param(
            "on",
            "{repeated_cleanup: {min_tests: 2}}",
            "project",
            id="parameters-only",
        ),
        pytest.param(
            "{state: on, repeated_cleanup: {min_tests: 3}}",
            "{repeated_cleanup: {min_tests: 2}}",
            "project",
            id="mapping-over-mapping",
        ),
        pytest.param(
            "{state: on, repeated_cleanup: {min_tests: 2}}",
            "{state: on, repeated_cleanup: {min_tests: 2}}",
            "base",
            id="repeated-mapping",
        ),
        pytest.param(
            "{state: on, repeated_cleanup: {min_tests: 2}}",
            "on",
            "project",
            id="scalar-drops-parameters",
        ),
        pytest.param(
            "on",
            "{state: on, reason: Shared fixtures own the cleanup.}",
            "project",
            id="reason",
        ),
        pytest.param(
            "{state: on, repeated_cleanup: {min_tests: 2}}",
            None,
            "base",
            id="only-the-base",
        ),
    ],
)
def test_the_last_file_that_changes_an_entry_is_its_source(
    tmp_path: Path, *, inherited: str, entry: str | None, source: str
) -> None:
    base = f"rules: {{{CLEANUP}: {inherited}}}\n"
    rules = f"rules: {{{CLEANUP}: {entry}}}\n" if entry else ""
    write_project(
        tmp_path,
        {
            "base.yml": base,
            "smelt.yml": (
                "version: 5\nextends: [base.yml]\n"
                f"project: {{root_packages: [app]}}\n{rules}"
            ),
            "app/__init__.py": "",
        },
    )
    settings = _settings(tmp_path)
    policy = effective_policy(settings)
    file = "smelt.yml" if source == "project" else "base.yml"
    key = f"rules.{CLEANUP}"

    assert policy.rule_sources[CLEANUP].to_json() == {
        "source": source,
        "key": key,
        "file": file,
    }
    origins = declared_origins(settings.loaded, policy.rule_sources)
    assert settings.loaded.display_source(origins[key]) == file
    line = next(line for line in policy.to_yaml().splitlines() if CLEANUP in line)
    assert line.endswith(f"  # {source}: {file}")


def test_origins_omit_an_entry_that_repeats_a_default_or_a_policy(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\nproject: {root_packages: [app]}\ntests: {layout: mirror}\n"
                "rules:\n  architecture/unknown-layer: on\n"
                "  tests/misplaced-test: on\n  complexity/unused-definition: on\n"
            ),
            "app/__init__.py": "",
        },
    )
    settings = _settings(tmp_path)

    origins = declared_origins(settings.loaded, effective_policy(settings).rule_sources)

    assert [key for key in origins if key.startswith("rules.")] == [
        "rules.complexity/unused-definition"
    ]


def test_a_limit_without_a_state_shows_the_effective_state(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        f"version: 5\nextends: base.yml\nproject: {{root_packages: [app]}}\nrules: {{{POSITIONAL}: {{max: 2}}}}\n",
        "rules: {tests/excess-patches: {max: 1}}\n",
    )

    rules = _rules(policy)
    assert (rules[POSITIONAL]["state"], rules[POSITIONAL]["max"]) == ("on", 2)
    assert rules["tests/excess-patches"]["state"] == "on"
    assert policy.rule_sources["tests/excess-patches"] == RuleOrigin(
        "base", "rules.tests/excess-patches", "base.yml"
    )


@pytest.mark.parametrize(
    ("policy", "rule", "key"),
    [
        pytest.param(
            "architecture: {wiring: [app.wiring], composition_root: []}",
            "architecture/composition-root-leak",
            "architecture.wiring",
            id="second-key-of-a-policy",
        ),
        pytest.param(
            "architecture: {import_graph: {cycles: [modules]}}",
            "architecture/import-cycle",
            "architecture.import_graph.cycles",
            id="cycle-scopes",
        ),
        pytest.param(
            "style: {imports: absolute}",
            "layout/import-style-convention",
            "style.imports",
            id="style",
        ),
        pytest.param(
            "overrides: {api: {match: app.api, style: {imports: absolute}}}",
            "layout/import-style-convention",
            "overrides.api.imports",
            id="override",
        ),
    ],
)
def test_a_policy_names_the_key_that_activates_its_rule(
    tmp_path: Path, policy: str, *, rule: str, key: str
) -> None:
    effective = _policy(
        tmp_path, f"version: 5\nproject: {{root_packages: [app]}}\n{policy}\n"
    )

    assert effective.rule_sources[rule] == RuleOrigin("policy", key, "smelt.yml")


def test_a_member_architecture_names_the_member_file(tmp_path: Path) -> None:
    settings = _settings(write_project(tmp_path, MEMBER_ARCHITECTURES))

    origin = effective_policy(settings).rule_sources[
        "architecture/forbidden-layer-dependency"
    ]

    assert origin.source == "policy"
    assert origin.key is not None
    assert origin.key.startswith("members.")
    assert origin.key.endswith(".architecture.layers")


def test_the_list_matches_the_rules_reported_as_on(tmp_path: Path) -> None:
    files = {
        "smelt.yml": (
            "version: 5\nproject: {root_packages: [app]}\ntests: {layout: mirror}\n"
            "style: {imports: absolute}\n"
            f"rules: {{{POSITIONAL}: {{max: 2}}, meta: off, {PRIVATE}: on}}\n"
        ),
        "app/__init__.py": "",
    }
    settings = _settings(write_project(tmp_path, files))
    policy = effective_policy(settings)

    active = {
        rule.name: status.state
        for rule in settings.rules.rules
        if (status := settings.status(rule)).state == "on"
    }
    shown = {
        name: value["state"] if isinstance(value, dict) else value
        for name, value in _rules(policy).items()
        if value != "off"
    }
    assert shown == active
    assert policy.rule_sources.keys() == _rules(policy).keys() - {"meta"}


def test_the_text_is_the_policy_as_yaml_with_the_sources_as_comments(
    tmp_path: Path,
) -> None:
    reason = "A long reason that wraps over the line width: " + "# words " * 12
    policy = _policy(
        tmp_path,
        "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n"
        f'rules: {{{POSITIONAL}: {{max: 2, reason: "{reason}"}}, visibility: off}}\n',
        f"rules: {{{PRIVATE}: on}}\n",
    )

    text = policy.to_yaml()

    assert yaml.safe_load(text) == policy.config
    lines = text.splitlines()
    assert "  architecture/unknown-layer: 'on'  # default" in lines
    assert f"  {POSITIONAL}:  # project: smelt.yml" in lines
    assert f"  {PRIVATE}: 'off'  # project: rules.visibility in smelt.yml" in lines
    assert "  visibility: 'off'" in lines


def test_dropped_list_entries_are_comments_above_the_policy(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n"
        "style: {forbidden_class_affixes: [Base, Api], forbidden_names: [utils, api]}\n",
        "style:\n  forbidden_names: [utils]\n"
        '  forbidden_class_affixes: [Base, Abstract, "Im\\npl"]\n',
    )

    text = policy.to_yaml()

    assert text.splitlines()[:2] == [
        '# style.forbidden_class_affixes in smelt.yml drops Abstract, "Im\\npl" from base.yml',
        "version: 5",
    ]
    assert yaml.safe_load(text) == policy.config


def test_extended_lists_are_complete_and_name_their_files(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n"
        "style: {forbidden_names: {extend: [utils, manager]}}\n",
        "style: {forbidden_names: [utils, helpers]}\n",
    )

    text = policy.to_yaml()
    assert text.splitlines()[0] == (
        "# style.forbidden_names extends base.yml with manager from smelt.yml"
    )
    names = yaml.safe_load(text)["style"]["forbidden_names"]
    assert names == ["utils", "helpers", "manager"]
    assert [item.to_json() for item in policy.extended_lists] == [
        {
            "key": "style.forbidden_names",
            "entries": [
                {"entry": "utils", "file": "base.yml"},
                {"entry": "helpers", "file": "base.yml"},
                {"entry": "manager", "file": "smelt.yml"},
            ],
        }
    ]


def test_dormant_rules_are_comments_and_not_part_of_the_policy(tmp_path: Path) -> None:
    rule = "modeling/prefer-domain-exception"
    policy = _policy(
        tmp_path,
        "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n",
        f"rules: {{{rule}: on}}\n",
    )

    text = policy.to_yaml()

    assert text.splitlines()[:2] == [
        f"# {rule} (enabled in base.yml) is dormant until the rule sets base to the project exception",
        "version: 5",
    ]
    assert yaml.safe_load(text) == policy.config
    assert rule not in _rules(policy)
    assert rule not in policy.rule_sources
