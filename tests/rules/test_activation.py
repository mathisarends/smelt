from pathlib import Path

import pytest

from smelt.config import ConfigError, LoadedConfig
from smelt.config.models import SmeltConfig
from smelt.engine.rules.selection import active_rules
from smelt.engine.rules.settings import RuleSettings
from smelt.engine.rules.usage import RuleStatus
from smelt.rules.base import Rule
from smelt.rules.registry import build_rule_set

BASELINE = {
    "architecture/unknown-layer",
    "meta/unused-suppression",
    "meta/missing-suppression-reason",
    "meta/missing-rule-policy",
    "meta/redundant-exclusion",
    "meta/uncovered-package-facade",
}


def _loaded(extra: dict[str, object]) -> LoadedConfig:
    config = SmeltConfig.model_validate(
        {"version": 5, "project": {"root_packages": ["app"]}, **extra}
    )
    return LoadedConfig(config, Path("smelt.yml"))


def _active(
    extra: dict[str, object],
    *,
    select: tuple[str, ...] = (),
) -> set[str]:
    return {
        rule.code
        for rule in active_rules(build_rule_set(), _loaded(extra), select=select)
    }


def _checked(extra: dict[str, object]) -> set[str]:
    return _active(extra) - BASELINE


def test_markdown_rules_have_independent_activation() -> None:
    docs = {"markdown": ["docs/*.md"], "prose_budgets": {"README.md": 200}}
    assert _checked({"docs": docs}) == {"docs/excess-document-words"}
    assert _checked({"docs": {"markdown": ["docs/*.md"]}}) == set()
    assert _checked({"docs": {"allow": []}}) == set()
    assert _checked({"docs": {"allow": ["README.md"]}}) == {"docs/forbidden-document"}
    assert _checked({"rules": {"docs/excess-instruction-words": {"max": 0}}}) == {
        "docs/excess-instruction-words",
    }
    assert _checked({"rules": {"docs/missing-document-budget": "on"}}) == {
        "docs/missing-document-budget",
    }


def test_minimal_configuration_runs_only_the_small_baseline() -> None:
    assert _active({}) == BASELINE
    assert not Rule.enabled_by_default
    assert Rule.activation is None


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        pytest.param(
            {"architecture": {"layers": {"domain": {"path": "domain"}}}},
            {"architecture/forbidden-layer-dependency"},
            id="layers",
        ),
        pytest.param(
            {"architecture": {"features": {"root": "app.features"}}},
            {"architecture/cross-feature-import"},
            id="features",
        ),
        pytest.param(
            {
                "architecture": {
                    "layers": {"domain": {"path": "domain"}},
                    "third_party": {},
                }
            },
            {"architecture/forbidden-layer-dependency"},
            id="closed-layers",
        ),
        pytest.param(
            {"architecture": {"third_party": {"app.files": ["yaml"]}}},
            {"architecture/forbidden-importer"},
            id="reserved-library",
        ),
        pytest.param(
            {
                "architecture": {
                    "optional_imports": {
                        "audio": {"entries": ["app"], "imports": ["sounddevice"]}
                    }
                }
            },
            {"architecture/eager-optional-import"},
            id="optional-imports",
        ),
        pytest.param(
            {"architecture": {"shared": ["app.shared"]}},
            {"architecture/shared-imports-feature"},
            id="shared-modules",
        ),
        pytest.param(
            {
                "architecture": {
                    "layers": {"infrastructure": {"modules": ["app.platform"]}}
                }
            },
            {
                "architecture/forbidden-layer-dependency",
                "architecture/shared-imports-feature",
            },
            id="layers-with-shared-modules",
        ),
        pytest.param(
            {"architecture": {"composition_root": ["app.main"]}},
            {"architecture/composition-root-leak"},
            id="composition-root",
        ),
        pytest.param(
            {"architecture": {"wiring": ["app.di"]}},
            {"architecture/composition-root-leak"},
            id="wiring",
        ),
        pytest.param(
            {"style": {"forbidden_names": ["utils"]}},
            {"layout/module-name-convention"},
            id="forbidden-names",
        ),
        pytest.param(
            {"style": {"module_import_exemptions": []}},
            {"complexity/excess-module-imports"},
            id="module-import-exemptions",
        ),
        pytest.param(
            {"style": {"file_naming": {"yaml_extension": "yaml"}}},
            {"layout/file-name-convention"},
            id="yaml-extension",
        ),
        pytest.param(
            {"style": {"file_naming": {"compose_basename": "compose"}}},
            {"layout/file-name-convention"},
            id="compose-filename",
        ),
        pytest.param(
            {"project": {"forbidden_directories": ["examples"]}},
            {"layout/forbidden-directory"},
            id="forbidden-directories",
        ),
        pytest.param(
            {"project": {"workspace": "uv", "workspace_layout": "src"}},
            {
                "architecture/undeclared-member-dependency",
                "layout/workspace-layout-convention",
            },
            id="workspace-layout",
        ),
        pytest.param(
            {"rules": {"architecture/uncovered-source": "on"}},
            {"architecture/uncovered-source"},
            id="uncovered-source",
        ),
        pytest.param(
            {"rules": {"tests/inline-cleanup": {"repeated_cleanup": {}}}},
            {"tests/inline-cleanup"},
            id="repeated-cleanup",
        ),
        pytest.param(
            {"rules": {"tests/unbounded-wait": {"polling_loops": True}}},
            {"tests/unbounded-wait"},
            id="polling-loops",
        ),
        pytest.param(
            {"rules": {"tests/missing-case-id": {"max_string_length": 100}}},
            {"tests/missing-case-id"},
            id="case-id-length",
        ),
        pytest.param(
            {"rules": {"tests/parameter-dependent-branch": {"expected_values": True}}},
            {"tests/parameter-dependent-branch"},
            id="conditional-expectations",
        ),
        pytest.param(
            {"tests": {"layout": "mirror"}},
            {"tests/misplaced-test"},
            id="mirror-layout",
        ),
        pytest.param(
            {"rules": {"tests/independent-case-loop": {"exception_loops": True}}},
            {"tests/independent-case-loop"},
            id="exception-loops",
        ),
        pytest.param(
            {"rules": {"tests/private-access": "on"}},
            {"tests/private-access"},
            id="private-access",
        ),
        pytest.param(
            {"tests": {"forbidden_mock_paths": ["tests/domain/**"]}},
            {"tests/forbidden-mock"},
            id="forbidden-mocks",
        ),
        pytest.param(
            {"rules": {"tests/string-patch-target": "on"}},
            {"tests/string-patch-target"},
            id="string-patch",
        ),
        pytest.param(
            {"rules": {"tests/excess-patches": {"state": "on", "max": 0}}},
            {"tests/excess-patches"},
            id="patch-limit",
        ),
        pytest.param(
            {"rules": {"tests/missing-outcome-check": "on"}},
            {"tests/missing-outcome-check"},
            id="missing-outcome",
        ),
        pytest.param(
            {"rules": {"tests/vacuous-assertion": "on"}},
            {"tests/vacuous-assertion"},
            id="vacuous-assertion",
        ),
        pytest.param(
            {"rules": {"tests/unbounded-wait": "on"}},
            {"tests/unbounded-wait"},
            id="unbounded-wait",
        ),
        pytest.param(
            {"rules": {"tests/independent-case-loop": "on"}},
            {"tests/independent-case-loop"},
            id="independent-loop",
        ),
        pytest.param(
            {"rules": {"tests/missing-await-assertion": "on"}},
            {"tests/missing-await-assertion"},
            id="missing-await",
        ),
        pytest.param(
            {"rules": {"visibility/prefer-private-symbol": "on"}},
            {"visibility/prefer-private-symbol"},
            id="private-symbol",
        ),
        pytest.param(
            {"rules": {"complexity/excess-attribute-depth": "on"}},
            {"complexity/excess-attribute-depth"},
            id="attribute-depth",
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
        pytest.param(
            {"public": []}, {"api/forbidden-module-import"}, id="empty-public-api"
        ),
        pytest.param(
            {"public": ["."], "symbols": {".": {"app.consumer": []}}},
            {
                "api/forbidden-module-import",
                "api/missing-required-module",
                "api/forbidden-symbol-import",
            },
            id="symbol-contract",
        ),
        pytest.param(
            {"public": ["."]},
            {"api/forbidden-module-import", "api/missing-required-module"},
            id="public-root",
        ),
        pytest.param(
            {"required": ["api"]}, {"api/missing-required-module"}, id="required-module"
        ),
        pytest.param(
            {"min_imports_to_bundle": 3},
            {"api/excess-package-import-paths"},
            id="bundle-threshold",
        ),
        pytest.param(
            {"module_import_exemptions": ["facades"]},
            {"complexity/excess-module-imports"},
            id="import-exemptions",
        ),
        pytest.param(
            {"min_importers_to_export": 3},
            {"api/missing-facade-export"},
            id="export-threshold",
        ),
        pytest.param(
            {"imports": {"style": "absolute"}},
            {"layout/import-style-convention"},
            id="absolute-imports",
        ),
        pytest.param(
            {"module_docstrings": "forbid"},
            {"layout/module-docstring-convention"},
            id="forbid-docstrings",
        ),
        pytest.param(
            {"future_annotations": "forbid"},
            {"typing/forbidden-future-annotations"},
            id="forbid-future",
        ),
        pytest.param(
            {"future_annotations": "when-needed"},
            {
                "typing/forbidden-future-annotations",
                "typing/redundant-future-annotations",
            },
            id="conditional-future",
        ),
        pytest.param(
            {"private_modules": "forbid"},
            {"layout/module-name-convention"},
            id="forbid-private-modules",
        ),
        pytest.param(
            {"ordering": {}, "rules": {"layout/definition-order": "on"}},
            {"layout/definition-order"},
            id="definition-order",
        ),
        pytest.param(
            {"rules": {"idioms/bundled-instance-assignment": "on"}},
            {"idioms/bundled-instance-assignment"},
            id="bundled-assignment",
        ),
        pytest.param(
            {"type_dispatch": {}},
            {"idioms/prefer-match-type-dispatch"},
            id="type-dispatch",
        ),
        pytest.param(
            {"rules": {"visibility/prefer-private-symbol": "on"}},
            {"visibility/prefer-private-symbol"},
            id="private-symbol",
        ),
        pytest.param(
            {"rules": {"layout/misplaced-static-helper": "on"}},
            {"layout/misplaced-static-helper"},
            id="static-helper",
        ),
        pytest.param(
            {"rules": {"complexity/excess-attribute-depth": "on"}},
            {"complexity/excess-attribute-depth"},
            id="attribute-depth",
        ),
        pytest.param(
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
            id="permissive-settings",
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
    ({"discriminator_name": "kind"}, {"modeling/discriminator-name-convention"}),
    ({"discriminator_position": "first"}, {"modeling/misplaced-discriminator"}),
    ({"module_logger_name": "logger"}, {"layout/module-logger-name-convention"}),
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
        pytest.param({"ordering": {"fix": "off"}}, id="ordering-fix-only"),
        pytest.param(
            {"module_docstrings": "allow", "type_dispatch": {"style": "allow"}},
            id="explicit-allow",
        ),
        pytest.param({"reexports": "allow"}, id="allow-reexports"),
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


@pytest.mark.parametrize(
    ("entries", "count"),
    [
        ({}, 1),
        ({"architecture/forbidden-layer-dependency": "on"}, 1),
        ({"architecture": "off"}, 0),
    ],
    ids=["activated-by-policy", "also-explicit", "family-disabled"],
)
def test_a_declared_policy_selects_its_rule_once_unless_disabled(
    entries: dict[str, str], count: int
) -> None:
    extra: dict[str, object] = {
        "architecture": {"layers": {"domain": {"path": "domain"}}},
        "rules": entries,
    }

    active = active_rules(build_rule_set(), _loaded(extra))

    assert [rule.code for rule in active].count(
        "architecture/forbidden-layer-dependency"
    ) == count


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
        _active({"rules": {rule: "on"}})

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


@pytest.mark.parametrize(
    "scopes",
    [
        pytest.param(["siblings"], id="one-scope"),
        pytest.param(["features", "layers", "siblings"], id="defaults"),
    ],
)
def test_declared_cycle_scopes_enable_the_cycle_check(scopes: list[str]) -> None:
    graph = {"import_graph": {"cycles": scopes}}
    assert _checked({"architecture": graph}) == {"architecture/import-cycle"}


@pytest.mark.parametrize(
    "graph",
    [
        pytest.param({}, id="no-settings"),
        pytest.param({"cycles": []}, id="no-scope"),
        pytest.param(
            {
                "transitive": True,
                "type_checking": "ignore",
                "type_checking_cycles": "ignore",
            },
            id="other-settings",
        ),
    ],
)
def test_an_import_graph_without_cycle_scopes_enables_nothing(
    graph: dict[str, object],
) -> None:
    assert _checked({"architecture": {"import_graph": graph}}) == set()


@pytest.mark.parametrize("selector", ["architecture/import-cycle", "architecture"])
def test_off_keeps_declared_cycle_scopes_unchecked(selector: str) -> None:
    graph = {"import_graph": {"cycles": ["modules"]}}
    assert _checked({"architecture": graph, "rules": {selector: "off"}}) == set()


def test_cycle_and_placement_checks_need_no_policy() -> None:
    checks = {"architecture/import-cycle", "architecture/unclassified-module"}
    assert _checked({"rules": dict.fromkeys(checks, "on")}) == checks
