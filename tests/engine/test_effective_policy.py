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
    "architecture/unknown-layer": "error",
    "meta/missing-rule-policy": "warning",
    "meta/missing-suppression-reason": "error",
    "meta/resolved-debt": "warning",
    "meta/uncovered-package-facade": "hint",
    "meta/unused-suppression": "warning",
}


def _settings(root: Path) -> RuleSettings:
    return RuleSettings(build_rule_set(lazy=True), load_config(root / "smelt.yml"))


def _policy(root: Path, policy: str, base: str = "{}\n") -> EffectivePolicy:
    project = {"smelt.yml": policy, "base.yml": base, "app/__init__.py": ""}
    return effective_policy(_settings(write_project(root, project)))


def _rules(policy: EffectivePolicy) -> dict[str, Any]:
    rules = policy.config["rules"]
    assert isinstance(rules, dict)
    return rules


def test_rules_without_an_entry_are_listed_with_their_source(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        "version: 4\nproject: {root_packages: [app]}\ntests: {layout: mirror}\n",
    )

    assert _rules(policy) == DEFAULTS | {"tests/misplaced-test": "error"}
    assert policy.rule_sources == {
        **dict.fromkeys(DEFAULTS, RuleOrigin("default")),
        "tests/misplaced-test": RuleOrigin("policy", "tests.layout", "smelt.yml"),
    }


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param("architecture/unknown-layer: error", id="default"),
        pytest.param("architecture/unknown-layer: 'on'", id="catalog-severity"),
        pytest.param("tests/misplaced-test: error", id="policy"),
        pytest.param("complexity/unused-definition: hint", id="base"),
    ],
)
def test_an_entry_that_repeats_the_inherited_severity_changes_nothing(
    tmp_path: Path, entry: str
) -> None:
    base = "rules: {complexity/unused-definition: hint}\n"
    policy = (
        "version: 4\nextends: base.yml\nproject: {root_packages: [app]}\n"
        "tests: {layout: mirror}\n"
    )

    without = _policy(tmp_path / "without", policy, base)
    repeated = _policy(tmp_path / "repeated", f"{policy}rules: {{{entry}}}\n", base)

    assert repeated == without
    assert repeated.to_yaml() == without.to_yaml()


@pytest.mark.parametrize(
    ("entries", "severity", "origin"),
    [
        pytest.param(
            "{}", "error", RuleOrigin("base", f"rules.{PRIVATE}", "base.yml"), id="base"
        ),
        pytest.param(
            f"{{{PRIVATE}: hint}}",
            "hint",
            RuleOrigin("project", f"rules.{PRIVATE}", "smelt.yml"),
            id="project",
        ),
        pytest.param(
            "{visibility: warning}",
            "warning",
            RuleOrigin("project", "rules.visibility", "smelt.yml"),
            id="family-cap",
        ),
        pytest.param(
            f"{{{PRIVATE}: 'off'}}",
            "off",
            RuleOrigin("project", f"rules.{PRIVATE}", "smelt.yml"),
            id="disabled",
        ),
    ],
)
def test_the_file_that_decides_the_severity_is_the_source(
    tmp_path: Path, entries: str, *, severity: str, origin: RuleOrigin
) -> None:
    policy = _policy(
        tmp_path,
        f"version: 4\nextends: base.yml\nproject: {{root_packages: [app]}}\nrules: {entries}\n",
        f"rules: {{{PRIVATE}: error}}\n",
    )

    assert _rules(policy)[PRIVATE] == severity
    assert policy.rule_sources[PRIVATE] == origin


@pytest.fixture(params=["base.yml", "pkg:house_policy/base.yml"])
def base_reference(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> str:
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    reference: str = request.param
    return reference


@pytest.mark.parametrize(
    ("inherited", "entry", "source"),
    [
        pytest.param("error", "hint", "project", id="scalar"),
        pytest.param("error", "error", "base", id="repeated-scalar"),
        pytest.param(
            "error",
            "{severity: error, repeated_cleanup: {min_tests: 2}}",
            "project",
            id="mapping-over-scalar",
        ),
        pytest.param(
            "error",
            "{repeated_cleanup: {min_tests: 2}}",
            "project",
            id="parameters-only",
        ),
        pytest.param(
            "{severity: error, repeated_cleanup: {min_tests: 3}}",
            "{repeated_cleanup: {min_tests: 2}}",
            "project",
            id="mapping-over-mapping",
        ),
        pytest.param(
            "{severity: error, repeated_cleanup: {min_tests: 2}}",
            "{severity: error, repeated_cleanup: {min_tests: 2}}",
            "base",
            id="repeated-mapping",
        ),
        pytest.param(
            "{severity: error, repeated_cleanup: {min_tests: 2}}",
            "error",
            "project",
            id="scalar-drops-parameters",
        ),
        pytest.param(
            "error",
            "{severity: error, reason: Shared fixtures own the cleanup.}",
            "project",
            id="reason",
        ),
        pytest.param(
            "{severity: error, repeated_cleanup: {min_tests: 2}}",
            None,
            "base",
            id="only-the-base",
        ),
    ],
)
def test_the_last_file_that_changes_an_entry_is_its_source(
    tmp_path: Path,
    base_reference: str,
    *,
    inherited: str,
    entry: str | None,
    source: str,
) -> None:
    base = f"rules: {{{CLEANUP}: {inherited}}}\n"
    rules = f"rules: {{{CLEANUP}: {entry}}}\n" if entry else ""
    write_project(tmp_path / "site", {"house_policy/base.yml": base})
    write_project(
        tmp_path / "project",
        {
            "base.yml": base,
            "smelt.yml": (
                f"version: 4\nextends: ['{base_reference}']\n"
                f"project: {{root_packages: [app]}}\n{rules}"
            ),
            "app/__init__.py": "",
        },
    )
    settings = _settings(tmp_path / "project")
    policy = effective_policy(settings)
    file = "smelt.yml" if source == "project" else base_reference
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
                "version: 4\nproject: {root_packages: [app]}\ntests: {layout: mirror}\n"
                "rules:\n  architecture/unknown-layer: error\n"
                "  tests/misplaced-test: error\n  meta/resolved-debt: hint\n"
            ),
            "app/__init__.py": "",
        },
    )
    settings = _settings(tmp_path)

    origins = declared_origins(settings.loaded, effective_policy(settings).rule_sources)

    assert [key for key in origins if key.startswith("rules.")] == [
        "rules.meta/resolved-debt"
    ]


def test_a_limit_without_a_severity_shows_the_effective_one(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        f"version: 4\nextends: base.yml\nproject: {{root_packages: [app]}}\nrules: {{{POSITIONAL}: {{max: 2}}}}\n",
        "rules: {tests/excess-patches: {max: 1}}\n",
    )

    rules = _rules(policy)
    assert (rules[POSITIONAL]["severity"], rules[POSITIONAL]["max"]) == ("warning", 2)
    assert rules["tests/excess-patches"]["severity"] == "error"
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
        tmp_path, f"version: 3\nproject: {{root_packages: [app]}}\n{policy}\n"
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
            "version: 3\nproject: {root_packages: [app]}\ntests: {layout: mirror}\n"
            "style: {imports: absolute}\n"
            f"rules: {{{POSITIONAL}: {{max: 2}}, meta: hint, {PRIVATE}: error}}\n"
        ),
        "app/__init__.py": "",
    }
    settings = _settings(write_project(tmp_path, files))
    policy = effective_policy(settings)

    active = {
        rule.name: status.severity
        for rule in settings.rules.rules
        if (status := settings.status(rule)).state == "on"
    }
    shown = {
        name: value["severity"] if isinstance(value, dict) else value
        for name, value in _rules(policy).items()
        if name != "meta"
    }
    assert shown == active
    assert policy.rule_sources.keys() == active.keys()


def test_the_text_is_the_policy_as_yaml_with_the_sources_as_comments(
    tmp_path: Path,
) -> None:
    reason = "A long reason that wraps over the line width: " + "# words " * 12
    policy = _policy(
        tmp_path,
        "version: 4\nextends: base.yml\nproject: {root_packages: [app]}\n"
        f'rules: {{{POSITIONAL}: {{max: 2, reason: "{reason}"}}, visibility: hint}}\n',
        f"rules: {{{PRIVATE}: error}}\n",
    )

    text = policy.to_yaml()

    assert yaml.safe_load(text) == policy.config
    lines = text.splitlines()
    assert "  architecture/unknown-layer: error  # default" in lines
    assert f"  {POSITIONAL}:  # project: smelt.yml" in lines
    assert f"  {PRIVATE}: hint  # project: rules.visibility in smelt.yml" in lines
    assert "  visibility: hint" in lines


def test_dropped_list_entries_are_comments_above_the_policy(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        "version: 4\nextends: base.yml\nproject: {root_packages: [app]}\n"
        "style: {forbidden_class_affixes: [Base, Api], forbidden_names: [utils, api]}\n",
        "style:\n  forbidden_names: [utils]\n"
        '  forbidden_class_affixes: [Base, Abstract, "Im\\npl"]\n',
    )

    text = policy.to_yaml()

    assert text.splitlines()[:2] == [
        '# style.forbidden_class_affixes in smelt.yml drops Abstract, "Im\\npl" from base.yml',
        "version: 4",
    ]
    assert yaml.safe_load(text) == policy.config


def test_extended_lists_are_complete_and_name_their_files(tmp_path: Path) -> None:
    policy = _policy(
        tmp_path,
        "version: 4\nextends: base.yml\nproject: {root_packages: [app]}\n"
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
        "version: 4\nextends: base.yml\nproject: {root_packages: [app]}\n",
        f"rules: {{{rule}: error}}\n",
    )

    text = policy.to_yaml()

    assert text.splitlines()[:2] == [
        f"# {rule} (error in base.yml) is dormant until style or a package override "
        "sets errors, including {}",
        "version: 4",
    ]
    assert yaml.safe_load(text) == policy.config
    assert rule not in _rules(policy)
    assert rule not in policy.rule_sources
