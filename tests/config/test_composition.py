from __future__ import annotations

from pathlib import Path

import pytest

from smelt.config import ConfigError, load_config
from smelt.config.models import RuleOverride
from smelt.engine.check import CheckOptions
from tests.helpers import check, write_project

_SMELT_POLICY = (Path(__file__).parents[2] / "smelt/policy/base.yml").read_text(
    encoding="utf-8"
)


def test_shared_policy_is_composed_before_defaults_and_workspace_discovery(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "policy/base.yml": "version: 5\nrules: {architecture/import-cycle: on, tests/unbounded-wait: on, tests/duplicate-test-double: {min_modules: 5}}\nproject: {source_roots: [src], test_roots: [tests]}\n",
            "first/smelt.yml": "extends: ../policy/base.yml\nrules: {architecture/uncovered-source: on}\narchitecture: {layers: {domain: []}, root_paths: {domain: domain}, layer_modules: {domain: [first]}}\n",
            "second/smelt.yml": "extends: ../policy/base.yml\nrules: {tests/unbounded-wait: on}\narchitecture: {layers: {domain: []}, root_paths: {domain: domain}, layer_modules: {domain: [second]}}\n",
            "first/src/first/__init__.py": "",
            "second/src/second/__init__.py": "",
        },
    )

    first = load_config(tmp_path / "first/smelt.yml")
    second = load_config(tmp_path / "second/smelt.yml")

    assert first.config.rules == {
        "tests/duplicate-test-double": RuleOverride(min_modules=5),
        "architecture/import-cycle": "on",
        "tests/unbounded-wait": "on",
        "architecture/uncovered-source": "on",
    }
    assert second.config.rules == {
        "tests/duplicate-test-double": RuleOverride(min_modules=5),
        "architecture/import-cycle": "on",
        "tests/unbounded-wait": "on",
    }
    assert first.config.project.root_packages == ("first",)
    assert second.config.project.root_packages == ("second",)
    assert first.config.strict_coverage
    assert not second.config.strict_coverage
    assert first.config.tests.duplicate_test_double_min_modules == 5
    assert first.inputs == (
        (tmp_path / "policy/base.yml").resolve(),
        (tmp_path / "first/smelt.yml").resolve(),
    )
    assert second.origins["rules.architecture/import-cycle"].endswith("policy/base.yml")
    assert second.origins["rules.tests/unbounded-wait"].endswith("second/smelt.yml")


def test_nested_parent_paths_and_explicit_empty_lists_replace(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "version: 5\nproject: {root_packages: [app], exclude: [generated/**]}\narchitecture:\n  layers: {domain: [application], application: []}\n  root_paths: {domain: domain, application: application}\ntests: {quality_exclude: [tests/generated/**]}\nignore: [{rule: architecture/forbidden-layer-dependency, paths: ['**']}]\n",
            "policy/team.yml": "extends: ../base.yml\narchitecture: {layers: {domain: []}}\n",
            "smelt.yml": "extends: policy/team.yml\nproject: {exclude: []}\ntests: {quality_exclude: []}\nignore: []\n",
        },
    )
    loaded = load_config(tmp_path / "smelt.yml")

    assert loaded.config.architecture.layers["domain"].path == "domain"
    assert loaded.config.architecture.layers["domain"].may_depend_on == ()
    assert loaded.config.project.exclude == ()
    assert loaded.config.tests.quality_exclude == ()
    assert loaded.config.ignore == ()
    assert len(loaded.inputs) == 3
    assert loaded.origins["architecture.layers.domain"].endswith("policy/team.yml")
    assert "project.exclude[0]" not in loaded.origins


def test_replacing_style_options_drops_their_inherited_legacy_reasons(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """
                version: 5
                project: {root_packages: [app]}
                style:
                  future_annotations: forbid
                  module_docstrings: require
                  reasons: {future_annotations: Old policy., module_docstrings: Keep this reason.}
                overrides:
                  app:
                    match: app
                    style:
                      future_annotations: allow
                      reasons: {future_annotations: Old package policy.}
                """,
            "smelt.yml": """
                extends: base.yml
                style:
                  future_annotations: {value: when-needed, reason: Current policy.}
                overrides:
                  app: {style: {future_annotations: forbid}}
                """,
        },
    )

    loaded = load_config(tmp_path / "smelt.yml")
    style = loaded.config.style

    assert style.future_annotations == "when-needed"
    assert style.reasons == {
        "future_annotations": "Current policy.",
        "module_docstrings": "Keep this reason.",
    }
    assert loaded.config.overrides["app"].style.future_annotations == "forbid"
    assert loaded.config.overrides["app"].style.reasons == {}
    assert "overrides.app.reasons.future_annotations" not in loaded.origins


def test_listed_bases_apply_in_order_before_the_file_itself(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "style.yml": "rules: {tests/unbounded-wait: on, architecture/import-cycle: on}\n",
            "team.yml": "rules: {tests/unbounded-wait: on, tests/duplicate-test-double: {min_modules: 5}}\n",
            "smelt.yml": "version: 5\nextends: [style.yml, team.yml]\nproject: {root_packages: [app]}\nrules: {architecture/import-cycle: on}\n",
        },
    )

    loaded = load_config(tmp_path / "smelt.yml")

    assert loaded.config.rules == {
        "tests/duplicate-test-double": RuleOverride(min_modules=5),
        "tests/unbounded-wait": "on",
        "architecture/import-cycle": "on",
    }
    assert loaded.config.tests.duplicate_test_double_min_modules == 5
    assert [path.name for path in loaded.inputs] == [
        "style.yml",
        "team.yml",
        "smelt.yml",
    ]
    assert loaded.origins["rules.tests/unbounded-wait"].endswith("team.yml")


@pytest.mark.parametrize(
    ("project_policy", "dormant"),
    [
        pytest.param(
            "",
            {
                "api/excess-package-import-paths",
                "api/missing-facade-export",
                "docs/excess-paragraph-words",
                "meta/empty-project-rule-scope",
                "meta/empty-project-rule-target",
                "meta/unknown-project-rule-package",
                "meta/unused-project-rule-exclusion",
                "modeling/prefer-domain-exception",
                "modeling/prefer-project-base-class",
            },
            id="no-project-policy",
        ),
        pytest.param(
            "style: {errors: {base: app.AppError}, bases: {pydantic.BaseModel: app.Model}}\n"
            "extensions: [.smelt/rules.py]\n"
            "rules: {docs/excess-paragraph-words: {max: 75}}\n"
            "architecture: {packages: [{match: app, min_imports_to_bundle: 3, "
            "min_importers_to_export: 2}]}\n",
            set(),
            id="project-policy",
        ),
    ],
)
def test_smelt_policy_activates_enabled_rules_with_a_policy(
    tmp_path: Path, project_policy: str, dormant: set[str]
) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": "version: 5\nextends: [.smelt/base.yml]\n"
            f"project: {{root_packages: [app]}}\n{project_policy}",
            ".smelt/rules.py": """
                from smelt.rules import classes, forbid
                forbid("project/no-helper", classes.named("Helper"), hint="Rename.")
            """,
            "app/__init__.py": "class AppError(Exception): ...\n",
        },
    )

    named = load_config(tmp_path / "smelt.yml").config.rules
    outcome = check(tmp_path)

    disabled = {name for name, value in named.items() if value == "off"}
    assert disabled == {"meta/uncovered-package-facade"}
    assert set(named) - {rule.name for rule in outcome.active} == dormant | disabled
    assert len(outcome.active) == len({rule.name for rule in outcome.active})
    assert outcome.report.configuration_diagnostics == ()


def test_smelt_policy_inherits_remaining_defaults_and_style_checks(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": "version: 5\nextends: .smelt/base.yml\nproject: {root_packages: [app]}\n",
            "app/__init__.py": "",
        },
    )
    implicit = {
        "api/reexport-convention",
        "idioms/prefer-match-type-dispatch",
        "meta/missing-rule-policy",
        "meta/resolved-debt",
        "meta/unused-suppression",
        "modeling/forbidden-class-affix",
        "modeling/missing-dataclass-option",
        "modeling/str-enum-value-convention",
        "typing/redundant-future-annotations",
    }

    named = load_config(root / "smelt.yml").config.rules
    active = {rule.name for rule in check(root).active}
    assert implicit.isdisjoint(named)
    assert implicit <= active
    assert {
        name for name, value in named.items() if isinstance(value, RuleOverride)
    } <= active


@pytest.mark.parametrize(
    ("project_rule", "count"),
    [
        ("", 0),
        ("rules: {complexity/excess-boolean-terms: {state: on, max: 3}}\n", 1),
    ],
)
def test_smelt_policy_limits_preserve_a_prior_disable_until_enabled(
    tmp_path: Path, project_rule: str, count: int
) -> None:
    root = write_project(
        tmp_path,
        {
            "team.yml": "rules: {complexity/excess-boolean-terms: off}\n",
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": (
                "version: 5\nextends: [team.yml, .smelt/base.yml]\n"
                "architecture: {shared: [app]}\n"
                f"project: {{root_packages: [app]}}\n{project_rule}"
            ),
            "app/__init__.py": (
                "def active(options):\n"
                "    if options.a and options.b and options.c and options.d:\n"
                "        return True\n"
                "    return False\n"
            ),
        },
    )
    rule = "complexity/excess-boolean-terms"
    findings = check(root, CheckOptions(select=(rule,))).report.violations

    assert [finding.rule for finding in findings] == [rule] * count


def test_smelt_policy_distinguishes_bounded_and_unbounded_test_polls(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": """\
                version: 5
                extends: .smelt/base.yml
                project: {root_packages: [app], test_roots: [tests]}
                """,
            "app/__init__.py": "",
            "tests/test_worker.py": """\
                import asyncio

                async def test_result(ready):
                    async with asyncio.timeout(1):
                        while not ready():
                            await asyncio.sleep(0)
                    while not ready():
                        await asyncio.sleep(0)
                    assert ready()
                """,
        },
    )

    assert [(v.code, v.line) for v in check(tmp_path).report.violations] == [
        ("tests/unbounded-wait", 7)
    ]


def test_smelt_policy_reports_ambiguous_pytest_cases(tmp_path: Path) -> None:
    at_limit = ["a" * 100, "b" * 100]
    over_limit = ["a" * 101, "b" * 101]
    write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": """\
                version: 5
                extends: .smelt/base.yml
                project: {root_packages: [app], test_roots: [tests]}
                """,
            "app/__init__.py": "",
            "tests/test_values.py": f"""
                from datetime import date

                import pytest

                @pytest.mark.parametrize("value", {at_limit!r})
                def test_short_values(value):
                    assert len(value) == 100

                @pytest.mark.parametrize("value", {over_limit!r})
                def test_long_values(value):
                    assert len(value) == 101

                @pytest.mark.parametrize("month", [1])
                def test_january(month):
                    assert date(2026, month, 1).month == 1

                @pytest.mark.parametrize("month", [1, 2])
                def test_weekday(month):
                    assert date(2026, month, 1).weekday() == (3 if month == 1 else 6)

                def test_invalid_months():
                    with pytest.raises(ValueError):
                        date(2026, 0, 1)
                    with pytest.raises(ValueError):
                        date(2026, 13, 1)
                """,
        },
    )

    findings = check(tmp_path).report.violations

    assert [item.code for item in findings] == [
        "tests/missing-case-id",
        "tests/redundant-parametrization",
        "tests/parameter-dependent-branch",
        "tests/bundled-exception-cases",
    ]


def test_smelt_policy_names_all_four_kinds_of_call_argument(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": """\
                version: 5
                extends: .smelt/base.yml
                project: {root_packages: [app]}
                architecture: {shared: [app]}
                """,
            "app/__init__.py": """\
                async def summarize(client, items, flag):
                    total = sum(item.price for item in items)
                    return Summary(
                        text=await client.read(),
                        labels=[item.label for item in items],
                        count=sum(item.active for item in items),
                        label="sale"
                        if flag
                        else "normal",
                        total=total,
                    )
                """,
        },
    )
    findings = check(tmp_path).report.violations
    assert [
        (item.code, item.line)
        for item in findings
        if item.code.startswith("complexity/inline-")
    ] == [
        ("complexity/inline-await-argument", 4),
        ("complexity/inline-comprehension-argument", 5),
        ("complexity/inline-aggregate-argument", 6),
        ("complexity/inline-conditional-argument", 7),
    ]


def test_smelt_policy_allows_four_terms_in_a_condition(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": """\
                version: 5
                extends: .smelt/base.yml
                project: {root_packages: [app]}
                architecture: {shared: [app]}
                """,
            "app/__init__.py": """\
                def may_enter(door, visitor):
                    if door.open and visitor.invited and visitor.sober and door.quiet:
                        return True
                    if door.open and visitor.invited and visitor.sober and door.quiet and door.staffed:
                        return True
                    return False
                """,
        },
    )

    terms = CheckOptions(select=("complexity/excess-boolean-terms",))
    [finding] = check(tmp_path, terms).report.violations

    assert finding.line == 4
    assert finding.expected is not None
    assert finding.expected["max_boolean_terms"] == 4


def test_smelt_policy_allows_schema_descriptions_but_reports_model_prose(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": """\
                version: 5
                extends: .smelt/base.yml
                project: {root_packages: [app]}
                architecture: {layers: {inputs: []}, layer_modules: {inputs: [app]}, third_party: {inputs: {allow: [pydantic]}}}
                """,
            "app/__init__.py": '''\
                from pydantic import BaseModel, ConfigDict, Field

                class Input(BaseModel):
                    """Search parameters."""
                    # Search term
                    query: str
                    """What to search for."""

                class Search(BaseModel):
                    model_config = ConfigDict(json_schema_extra={"description": "Search parameters."})
                    query: str = Field(description="What to search for.")
                ''',
        },
    )

    result = check(tmp_path)

    assert [(item.line, item.code) for item in result.report.violations] == [
        (4, "layout/forbidden-docstring"),
        (5, "layout/forbidden-comment"),
        (7, "layout/forbidden-docstring"),
    ]


def test_smelt_policy_distinguishes_optional_fields_from_keyword_contracts(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            ".smelt/base.yml": _SMELT_POLICY,
            "smelt.yml": "version: 5\nextends: .smelt/base.yml\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                from typing import TypedDict

                class Options(TypedDict):
                    retries: int

                def retry_count(options: Options) -> int:
                    return options["retries"]

                def send(**fields):
                    options = {"retries": 3}
                    connect(**options)
                    return {"name": fields["name"], "id": 1, "active": True}

                def payload(details):
                    return {**(details if details else {})}
                """,
            "app/validation.py": "import pydantic\n",
        },
    )
    result = check(tmp_path)
    assert {
        "pydantic/prefer-model",
        "idioms/conditional-dict-unpacking",
        "typing/implicit-keyword-contract",
        "modeling/anonymous-dict-return",
    } <= {finding.code for finding in result.report.violations}


@pytest.mark.parametrize(
    "value",
    [
        "[]",
        "null",
        "''",
        "'https://example.com/policy.yml'",
        "42",
        "[base.yml, 42]",
        "[base.yml, base.yml]",
    ],
)
def test_extends_requires_local_relative_paths(tmp_path: Path, value: str) -> None:
    write_project(tmp_path, {"smelt.yml": f"extends: {value}\n"})

    with pytest.raises(ConfigError, match="local relative file path") as caught:
        load_config(tmp_path / "smelt.yml")

    assert caught.value.issues[0].path == "extends"
    assert caught.value.source is not None
    assert caught.value.source.endswith("smelt.yml")


def test_missing_parent_names_the_referring_file_and_key(tmp_path: Path) -> None:
    write_project(tmp_path, {"smelt.yml": "extends: missing.yml\n"})

    with pytest.raises(ConfigError, match=r"cannot read.*missing.yml") as caught:
        load_config(tmp_path / "smelt.yml")

    assert caught.value.issues[0].path == "extends"
    assert caught.value.source is not None
    assert caught.value.source.endswith("smelt.yml")


def test_cycles_report_the_chain_even_with_equivalent_paths(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "extends: policy/base.yml\n",
            "policy/base.yml": "extends: ../policy/../smelt.yml\n",
        },
    )

    with pytest.raises(ConfigError, match="inheritance cycle") as caught:
        load_config(tmp_path / "smelt.yml")

    assert caught.value.issues[0].path == "extends"
    assert caught.value.source is not None
    assert caught.value.source.endswith("policy/base.yml")
    assert str(caught.value).count("smelt.yml") == 2


@pytest.mark.parametrize(
    ("base", "location"),
    [
        (
            "rules: {architecture/import-cycle: banana}",
            "rules.architecture/import-cycle",
        ),
        (
            "rules: {architecture/import-cycle: {state: off, reason: ' '}}",
            "rules.architecture/import-cycle.reason",
        ),
        ("architecture: {layerz: {}}", "architecture.layerz"),
    ],
)
def test_effective_validation_reports_the_base_origin(
    tmp_path: Path, base: str, location: str
) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": base,
            "smelt.yml": "extends: base.yml\nproject: {root_packages: [app]}\n"
            "version: 5\n",
        },
    )

    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path / "smelt.yml")

    [issue] = caught.value.issues
    assert issue.path == location
    assert issue.source is not None
    assert issue.source.endswith("base.yml")


def test_inherited_duplicate_yaml_keys_are_still_errors(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {architecture/import-cycle: on, architecture/import-cycle: off}\n",
            "smelt.yml": "extends: base.yml\nversion: 5\nproject: {root_packages: [app]}\n",
        },
    )

    with pytest.raises(ConfigError, match="duplicate key") as caught:
        load_config(tmp_path / "smelt.yml")

    assert caught.value.source is not None
    assert caught.value.source.endswith("base.yml")


def test_composition_never_supplies_missing_required_values(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {}\n",
            "smelt.yml": "extends: base.yml\nproject: {root_packages: [app]}\n",
        },
    )

    with pytest.raises(ConfigError, match=r"version: 5.*required"):
        load_config(tmp_path / "smelt.yml")


def test_recursive_yaml_aliases_are_configuration_errors(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: &loop {root_packages: [app], nested: *loop}\n"
        },
    )

    with pytest.raises(ConfigError, match="recursive YAML") as caught:
        load_config(tmp_path / "smelt.yml")

    assert caught.value.issues[0].path == "project.nested"


def test_deep_inheritance_is_bounded(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            f"policy{index}.yml": f"extends: policy{index + 1}.yml\n"
            for index in range(33)
        },
    )

    with pytest.raises(ConfigError, match="exceeds 32 files"):
        load_config(tmp_path / "policy0.yml")


def test_absolute_parent_paths_are_rejected(tmp_path: Path) -> None:
    write_project(
        tmp_path, {"smelt.yml": f"extends: '{(tmp_path / 'base.yml').as_posix()}'\n"}
    )

    with pytest.raises(ConfigError, match="local relative file path"):
        load_config(tmp_path / "smelt.yml")


def test_removed_preset_points_to_explicit_rules(tmp_path: Path) -> None:
    write_project(tmp_path, {"smelt.yml": "extends: smelt:recommended\nversion: 5\n"})

    with pytest.raises(ConfigError, match="list rules individually") as caught:
        load_config(tmp_path / "smelt.yml")

    assert caught.value.issues[0].path == "extends"


def test_invalid_rule_layer_reports_the_declaring_file_and_yaml_key(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {complexity/excess-positional-parameters: {max: 2}}\n",
            "smelt.yml": "extends: base.yml\nrules: {complexity/excess-positional-parameters: {}}\n",
            "app/__init__.py": "",
        },
    )
    with pytest.raises(ConfigError) as error:
        load_config(tmp_path / "smelt.yml")
    assert str(error.value) == (
        "invalid configuration in smelt.yml\n"
        "  rules.complexity/excess-positional-parameters: a rule entry must set a state or a rule parameter"
    )


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("pkg:house_policy/base.yml", id="single"),
        pytest.param("[base.yml, pkg:house_policy/base.yml]", id="listed"),
        pytest.param("pkg:house_policy", id="without-a-file"),
    ],
)
def test_a_package_base_names_the_command_that_replaces_it(
    tmp_path: Path, value: str
) -> None:
    write_project(tmp_path, {"base.yml": "", "smelt.yml": f"extends: {value}\n"})

    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path / "smelt.yml")

    [issue] = caught.value.issues
    assert issue.path == "extends"
    assert "run `smelt policy sync` and set extends: [.smelt/base.yml]" in issue.message
