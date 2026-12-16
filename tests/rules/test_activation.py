from pathlib import Path

import pytest

from smelt.config import ConfigError
from smelt.config.loader import LoadedConfig
from smelt.config.models import SmeltConfig
from smelt.diagnostics.violation import Severity
from smelt.engine.check import (
    CheckOptions,
    InvalidOptionError,
    _resolve_active_rules,  # smelt: ignore[tests/private-access] -- Exercise the private analysis primitive and its safety boundaries directly.
    rule_meta,
)
from smelt.engine.rule_settings import RuleSettings, RuleStatus
from smelt.rules.activation import PolicyActivation
from smelt.rules.base import Rule
from smelt.rules.registry import build_rule_set

BASELINE = {
    "architecture/unknown-layer",
    "meta/unused-suppression",
    "meta/missing-suppression-reason",
    "meta/resolved-debt",
    "meta/missing-rule-policy",
    "meta/uncovered-package-facade",
}


def _loaded(extra: dict[str, object]) -> LoadedConfig:
    config = SmeltConfig.model_validate(
        {"version": 3, "project": {"root_packages": ["app"]}, **extra}
    )
    return LoadedConfig(config, Path("smelt.yml"))


def _active(extra: dict[str, object], options: CheckOptions | None = None) -> set[str]:
    return {
        rule.code
        for rule, _ in _resolve_active_rules(
            build_rule_set(), _loaded(extra), options or CheckOptions()
        )
    }


def _checked(extra: dict[str, object]) -> set[str]:
    """The rules a configuration enables beyond the baseline."""
    return _active(extra) - BASELINE


def test_minimal_configuration_runs_only_the_small_baseline() -> None:
    assert _active({}) == BASELINE
    assert not Rule.enabled_by_default
    assert Rule.activation is None


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        (
            {"architecture": {"layers": {"domain": {"path": "domain"}}}},
            {"architecture/forbidden-layer-dependency"},
        ),
        (
            {"architecture": {"features": {"root": "app.features"}}},
            {"architecture/cross-feature-import"},
        ),
        (
            {
                "architecture": {
                    "layers": {"domain": {"path": "domain", "third_party": "deny"}}
                }
            },
            {"architecture/forbidden-layer-dependency"},
        ),
        (
            {"architecture": {"importers": {"yaml": {"only": []}}}},
            {"architecture/forbidden-importer"},
        ),
        (
            {
                "architecture": {
                    "optional_imports": {
                        "audio": {"entries": ["app"], "imports": ["sounddevice"]}
                    }
                }
            },
            {"architecture/eager-optional-import"},
        ),
        (
            {"architecture": {"shared": ["app.shared"]}},
            {"architecture/shared-imports-feature"},
        ),
        (
            {
                "architecture": {
                    "layers": {"infrastructure": {"modules": ["app.platform"]}}
                }
            },
            {
                "architecture/forbidden-layer-dependency",
                "architecture/shared-imports-feature",
            },
        ),
        (
            {"architecture": {"composition_root": ["app.main"]}},
            {"architecture/composition-root-leak"},
        ),
        (
            {"architecture": {"wiring": ["app.di"]}},
            {"architecture/composition-root-leak"},
        ),
        ({"style": {"forbidden_names": ["utils"]}}, {"layout/module-name-convention"}),
        (
            {"style": {"module_import_exemptions": []}},
            {"complexity/excess-module-imports"},
        ),
        (
            {"style": {"file_naming": {"yaml_extension": "yaml"}}},
            {"layout/file-name-convention"},
        ),
        (
            {"style": {"file_naming": {"compose_basename": "compose"}}},
            {"layout/file-name-convention"},
        ),
        (
            {"project": {"workspace": "uv", "workspace_layout": "src"}},
            {
                "architecture/undeclared-member-dependency",
                "layout/workspace-layout-convention",
            },
        ),
        (
            {"rules": {"architecture/uncovered-source": "error"}},
            {"architecture/uncovered-source"},
        ),
        (
            {"rules": {"tests/inline-cleanup": {"repeated_cleanup": {}}}},
            {"tests/inline-cleanup"},
        ),
        ({"tests": {"layout": "mirror"}}, {"tests/misplaced-test"}),
        ({"rules": {"tests/private-access": "error"}}, {"tests/private-access"}),
        (
            {"tests": {"forbidden_mock_paths": ["tests/domain/**"]}},
            {"tests/forbidden-mock"},
        ),
        (
            {"rules": {"tests/string-patch-target": "error"}},
            {"tests/string-patch-target"},
        ),
        (
            {"rules": {"tests/excess-patches": {"severity": "error", "max": 0}}},
            {"tests/excess-patches"},
        ),
        (
            {"rules": {"tests/missing-outcome-check": "warning"}},
            {"tests/missing-outcome-check"},
        ),
        (
            {"rules": {"tests/vacuous-assertion": "warning"}},
            {"tests/vacuous-assertion"},
        ),
        ({"rules": {"tests/unbounded-wait": "warning"}}, {"tests/unbounded-wait"}),
        (
            {"rules": {"tests/independent-case-loop": "hint"}},
            {"tests/independent-case-loop"},
        ),
        (
            {"rules": {"tests/missing-await-assertion": "warning"}},
            {"tests/missing-await-assertion"},
        ),
        (
            {"rules": {"visibility/prefer-private-symbol": "warning"}},
            {"visibility/prefer-private-symbol"},
        ),
        (
            {"rules": {"complexity/excess-attribute-depth": "hint"}},
            {"complexity/excess-attribute-depth"},
        ),
    ],
)
def test_a_project_policy_or_a_rules_entry_enables_its_rule(
    extra: dict[str, object], expected: set[str]
) -> None:
    assert _checked(extra) == expected


@pytest.mark.parametrize(
    ("policy", "expected"),
    [
        ({"public": []}, {"api/forbidden-module-import"}),
        (
            {"public": ["."], "symbols": {".": {"app.consumer": []}}},
            {
                "api/forbidden-module-import",
                "api/missing-required-module",
                "api/forbidden-symbol-import",
            },
        ),
        (
            {"public": ["."]},
            {"api/forbidden-module-import", "api/missing-required-module"},
        ),
        ({"required": ["api"]}, {"api/missing-required-module"}),
        ({"min_imports_to_bundle": 3}, {"api/excess-package-import-paths"}),
        (
            {"module_import_exemptions": ["facades"]},
            {"complexity/excess-module-imports"},
        ),
        ({"min_importers_to_export": 3}, {"api/missing-facade-export"}),
        ({"imports": {"style": "absolute"}}, {"layout/import-style-convention"}),
        ({"module_docstrings": "forbid"}, {"layout/module-docstring-convention"}),
        ({"future_annotations": "forbid"}, {"typing/forbidden-future-annotations"}),
        (
            {"future_annotations": "when-needed"},
            {
                "typing/forbidden-future-annotations",
                "typing/redundant-future-annotations",
            },
        ),
        ({"private_modules": "forbid"}, {"layout/module-name-convention"}),
        (
            {"ordering": {}, "rules": {"layout/definition-order": "error"}},
            {"layout/definition-order"},
        ),
        (
            {"rules": {"idioms/bundled-instance-assignment": "error"}},
            {"idioms/bundled-instance-assignment"},
        ),
        ({"type_dispatch": {}}, {"idioms/prefer-match-type-dispatch"}),
        (
            {"rules": {"visibility/prefer-private-symbol": "warning"}},
            {"visibility/prefer-private-symbol"},
        ),
        (
            {"rules": {"layout/misplaced-static-helper": "hint"}},
            {"layout/misplaced-static-helper"},
        ),
        (
            {"rules": {"complexity/excess-attribute-depth": "hint"}},
            {"complexity/excess-attribute-depth"},
        ),
        (
            {
                "module_docstrings": "allow",
                "future_annotations": "allow",
                "private_modules": "allow",
                "ordering": {},
                "type_dispatch": {"style": "allow"},
                "rules": {
                    "visibility/prefer-private-symbol": "off",
                    "layout/misplaced-static-helper": "off",
                    "idioms/bundled-instance-assignment": "off",
                    "layout/definition-order": "off",
                },
            },
            set(),
        ),
    ],
)
def test_a_package_policy_or_a_rules_entry_enables_its_rule(
    policy: dict[str, object], expected: set[str]
) -> None:
    entry = {"api": {"match": "app", **policy}}
    options: dict[str, object] = (
        {"architecture": {"packages": entry}}
        if policy.keys()
        & {"public", "required", "min_imports_to_bundle", "min_importers_to_export"}
        else {
            "overrides": {
                "api": {
                    "match": "app",
                    "style": {k: v for k, v in policy.items() if k != "rules"},
                    "rules": policy.get("rules", {}),
                }
            }
        }
    )
    assert _checked(options) == expected


SHARED_OPTIONS = [
    ({"module_import_exemptions": []}, {"complexity/excess-module-imports"}),
    ({"imports": {"style": "absolute"}}, {"layout/import-style-convention"}),
    ({"module_docstrings": "require"}, {"layout/module-docstring-convention"}),
    (
        {"future_annotations": "when-needed"},
        {"typing/forbidden-future-annotations", "typing/redundant-future-annotations"},
    ),
    ({"private_modules": "forbid"}, {"layout/module-name-convention"}),
    ({"type_dispatch": {}}, {"idioms/prefer-match-type-dispatch"}),
    ({"public_attribute_boundary": "module"}, {"visibility/prefer-private-symbol"}),
    ({"private_attribute_boundary": "package"}, {"visibility/foreign-private-access"}),
    ({"navigation": {}}, {"complexity/excess-attribute-depth"}),
    ({"str_enum_values": "auto"}, {"modeling/str-enum-value-convention"}),
    ({"dataclass_options": []}, {"modeling/missing-dataclass-option"}),
    ({"bases": {}}, {"modeling/prefer-project-base-class"}),
    ({"errors": {}}, {"modeling/prefer-domain-exception"}),
    ({"reexports": "all"}, {"api/reexport-convention"}),
    ({"reexports": "alias"}, {"api/reexport-convention"}),
]


@pytest.mark.parametrize(("policy", "expected"), SHARED_OPTIONS)
@pytest.mark.parametrize("level", ["style", "contract"])
def test_a_single_rule_option_enables_its_rule(
    policy: dict[str, object], expected: set[str], level: str
) -> None:
    structure: dict[str, object] = (
        {"style": policy}
        if level == "style"
        else {"overrides": {"api": {"match": "app", "style": policy}}}
    )
    assert _checked(structure) == expected


@pytest.mark.parametrize(
    "policy",
    [
        {"ordering": {"fix": "off"}},
        {"module_docstrings": "allow", "type_dispatch": {"style": "allow"}},
        {"reexports": "allow"},
    ],
)
def test_modifiers_and_allow_values_declare_no_policy(
    policy: dict[str, object],
) -> None:
    assert _checked({"style": policy}) == set()


def test_off_keeps_a_declared_policy_unchecked() -> None:
    assert (
        _checked(
            {
                "style": {"module_import_exemptions": []},
                "rules": {"complexity/excess-module-imports": "off"},
            }
        )
        == set()
    )


def test_a_broad_off_keeps_a_declared_policy_unchecked() -> None:
    assert (
        _checked(
            {
                "architecture": {"layers": {"domain": {"path": "domain"}}},
                "rules": {"architecture": "off"},
            }
        )
        == set()
    )


def test_a_rules_entry_sets_the_severity_of_a_declared_policy() -> None:
    extra: dict[str, object] = {
        "architecture": {"layers": {"domain": {"path": "domain"}}},
        "rules": {"architecture/forbidden-layer-dependency": "warning"},
    }

    active = _resolve_active_rules(build_rule_set(), _loaded(extra), CheckOptions())

    assert [
        severity.value
        for rule, severity in active
        if rule.code == "architecture/forbidden-layer-dependency"
    ] == ["warning"]


def test_a_declared_policy_runs_its_rule_at_the_catalog_severity() -> None:
    extra: dict[str, object] = {
        "architecture": {"layers": {"domain": {"path": "domain"}}}
    }

    active = _resolve_active_rules(build_rule_set(), _loaded(extra), CheckOptions())

    assert [
        (severity, rule.default_severity)
        for rule, severity in active
        if rule.code == "architecture/forbidden-layer-dependency"
    ] == [(Severity.ERROR, Severity.ERROR)]


def test_a_broad_selector_caps_the_rule_of_a_declared_policy() -> None:
    extra: dict[str, object] = {
        "architecture": {"layers": {"domain": {"path": "domain"}}},
        "rules": {"architecture": "hint"},
    }

    active = _resolve_active_rules(build_rule_set(), _loaded(extra), CheckOptions())

    assert [
        severity
        for rule, severity in active
        if rule.code == "architecture/forbidden-layer-dependency"
    ] == [Severity.HINT]


@pytest.mark.parametrize(
    "rule",
    [
        "architecture/forbidden-layer-dependency",
        "layout/import-style-convention",
        "tests/misplaced-test",
    ],
)
def test_a_rule_without_its_required_policy_is_a_config_error(rule: str) -> None:
    with pytest.raises(ConfigError, match="policy is missing") as caught:
        _active({"rules": {rule: "error"}})

    assert caught.value.issues[0].path == f"rules.{rule}"


def test_a_rule_with_built_in_defaults_needs_no_policy() -> None:
    assert _checked({"rules": {"complexity/excess-positional-parameters": "on"}}) == {
        "complexity/excess-positional-parameters"
    }


def test_an_override_option_is_enabled_in_that_override() -> None:
    settings = RuleSettings(
        build_rule_set(),
        _loaded(
            {
                "overrides": {
                    "api": {"match": "app", "style": {"module_import_exemptions": []}}
                }
            }
        ),
    )

    [(rule, locations)] = settings.policy_enablements()

    assert rule.code == "complexity/excess-module-imports"
    assert locations == (("overrides", "api", "rules"),)
    assert settings.status(rule) == RuleStatus("scoped")
    assert settings.global_value(rule) is None


def test_scope_settings_alone_do_not_enable_explicit_heuristics() -> None:
    assert (
        _active({"architecture": {"import_graph": {"cycles": ["siblings"]}}})
        == BASELINE
    )
    assert _active(
        {
            "rules": {
                "architecture/import-cycle": "error",
                "architecture/unclassified-module": "warning",
            }
        }
    ) == BASELINE | {"architecture/import-cycle", "architecture/unclassified-module"}


def test_family_selection_enables_opt_in_rules_and_replaces_normal_selection() -> None:
    expected = {
        rule.code
        for rule in build_rule_set().rules
        if rule.code.startswith("visibility/")
    }
    assert _active({}, CheckOptions(select=("visibility",))) == expected


def test_retired_smt_prefix_is_rejected_with_the_upgrade_hint() -> None:
    with pytest.raises(InvalidOptionError, match="code prefixes"):
        _active({}, CheckOptions(select=("smt3",)))


def test_all_selects_every_supported_rule() -> None:
    assert _active({}, CheckOptions(select=("ALL",))) == {
        rule.code for rule in build_rule_set().rules
    }


def test_off_and_ignore_win_over_explicit_selection() -> None:
    active = _active(
        {"rules": {"architecture/import-cycle": "off"}},
        CheckOptions(select=("ALL",), ignore=("layout",)),
    )
    assert "architecture/import-cycle" not in active
    assert not any(code.startswith("layout/") for code in active)
    assert _active({}, CheckOptions(ignore=("ALL",))) == set()


def test_ignore_all_cannot_silence_the_coverage_guard() -> None:
    with pytest.raises(InvalidOptionError, match="strict coverage"):
        _active(
            {"rules": {"architecture/uncovered-source": "error"}},
            CheckOptions(ignore=("ALL",)),
        )


@pytest.mark.parametrize("value", ["warning", "hint"])
def test_the_coverage_guard_only_reports_errors(value: str) -> None:
    with pytest.raises(ConfigError, match="always reports errors"):
        _active({"rules": {"architecture/uncovered-source": value}})


def test_a_broad_off_leaves_the_coverage_guard_enabled() -> None:
    assert "architecture/uncovered-source" in _active(
        {"rules": {"architecture/uncovered-source": "error", "ALL": "off"}}
    )


def test_strict_coverage_still_runs_outside_a_select_prefix() -> None:
    assert "architecture/uncovered-source" in _active(
        {"rules": {"architecture/uncovered-source": "error"}},
        CheckOptions(select=("architecture",)),
    )


def test_catalog_exposes_every_rule_activation_decision() -> None:
    modes = {
        rule.code: rule_meta(rule).activation["mode"] for rule in build_rule_set().rules
    }
    assert {code for code, mode in modes.items() if mode == "default"} == BASELINE
    assert set(modes.values()) == {"default", "policy", "explicit"}
    for rule in build_rule_set().rules:
        activation = getattr(rule, "activation", None)
        assert (modes[rule.code] == "policy") == (activation is not None)
        if activation is not None:
            assert isinstance(activation, PolicyActivation)
            assert activation.description.strip()
            assert not rule_meta(rule).enabled_by_default


def test_the_mirror_layout_is_required_but_does_not_enable_mirror_reviews() -> None:
    rules = build_rule_set()
    rule = rules.lookup("tests/missing-mirror-test")
    assert rule is not None
    without = RuleSettings(rules, _loaded({}))
    mirrored = RuleSettings(rules, _loaded({"tests": {"layout": "mirror"}}))

    assert without.status(rule) == RuleStatus("needs policy")
    assert mirrored.status(rule) == RuleStatus("off")
    assert "tests/missing-mirror-test" not in _checked({"tests": {"layout": "mirror"}})
    assert rule_meta(rule).activation == {
        "mode": "explicit",
        "description": "Enable by rule setting or --select. "
        "It finds nothing unless tests.layout is mirror.",
    }
