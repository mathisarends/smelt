from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import load_config
from smelt.engine.briefing import TargetError, build_briefing, resolve_target
from smelt.engine.briefing_text import render_briefing
from smelt.engine.check import CheckOptions, CheckOutcome, run_check
from tests.helpers import FIXTURES, MEMBER_ARCHITECTURES, check, write_project

if TYPE_CHECKING:
    from pathlib import Path

GATEWAY = FIXTURES / "gateway"


def test_planned_module_explains_its_inherited_layer(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "extends: layer-policy.yml\n",
            "layer-policy.yml": """\
version: 3
project: {root_packages: [app]}
architecture:
  layers:
    adapters: {modules: [app.api]}
    values: {modules: [app.api.types]}
""",
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            "app/api/types/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    target = resolve_target(ctx, "app/api/types/new_model.py")
    briefing = build_briefing(
        ctx, target, outcome.report, loaded=load_config(root / "smelt.yml")
    )

    result = briefing.to_json()
    assert result["layer"] == "values"
    assert result["layer_assignment"] == {
        "key": "architecture.layers.values.modules[0]",
        "source": "layer-policy.yml",
        "prefix": "app.api.types",
        "inherited": True,
    }


def test_briefing_exposes_canonical_file_naming(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nstyle: {file_naming: {yaml_extension: yml, compose_basename: compose}}\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(tmp_path)
    briefing = build_briefing(
        outcome.context, resolve_target(outcome.context, None), outcome.report
    )
    assert briefing.to_json()["file_naming"] == {
        "yaml_extension": "yml",
        "compose_basename": "compose",
    }
    rendered = render_briefing(briefing, outcome.context)
    assert "File naming: yaml_extension: yml" in rendered
    assert "File naming: compose_basename: compose" in rendered


def test_briefing_exposes_canonical_ownership_and_independent_cycle_policy(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\narchitecture:\n  canonical_exports: {app.api.Service: app.Service}\n  import_graph: {cycles: [modules], type_checking_cycles: ignore}\n",
            "app/__init__.py": "from .api import Service\n",
            "app/api.py": "class Service: pass\n",
        },
    )
    outcome = check(tmp_path)
    briefing = build_briefing(
        outcome.context, resolve_target(outcome.context, None), outcome.report
    )
    assert briefing.to_json()["canonical_exports"] == {"app.api.Service": "app.Service"}
    assert briefing.to_json()["imports"]["type_checking_cycles"] == "ignore"
    assert "Canonical export: app.api.Service -> app.Service" in render_briefing(
        briefing, outcome.context
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("visibility/prefer-private-symbol", "warning"),
        ("layout/misplaced-static-helper", "hint"),
        ("complexity/excess-attribute-depth", "hint"),
        ("modeling/forbidden-class-affix", "error"),
    ],
)
def test_member_policy_is_available_before_writing_a_module(
    tmp_path: Path, key: str, value: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject: {{root_packages: [app]}}\noverrides:\n  helpers: {{match: app, rules: {{{key}: {value}}}}}",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(
        ctx, resolve_target(ctx, "app/planned.py"), outcome.report
    )
    assert briefing.to_json()["rules"][key] == value
    assert f"Rule: {key}: {value}" in render_briefing(briefing, ctx)


def test_type_dispatch_policy_is_visible_before_writing_a_module(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\noverrides:\n  dispatch: {match: app, style: {type_dispatch: {min_branches: 4}}}",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(
        ctx, resolve_target(ctx, "app/planned.py"), outcome.report
    )
    assert briefing.to_json()["type_dispatch_policy"]["min_branches"] == 4
    assert "Type dispatch: match from 4 branches" in render_briefing(briefing, ctx)


def test_instance_assignment_policy_is_visible_for_a_planned_module(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\noverrides:\n  fields:\n    match: app\n    rules:\n      idioms/bundled-instance-assignment: error\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(
        ctx, resolve_target(ctx, "app/planned.py"), outcome.report
    )
    assert briefing.to_json()["rules"]["idioms/bundled-instance-assignment"] == "error"
    assert "Rule: idioms/bundled-instance-assignment: error" in render_briefing(
        briefing, ctx
    )


@pytest.mark.parametrize(
    "flag",
    [
        "tests/missing-outcome-check",
        "tests/vacuous-assertion",
        "tests/unbounded-wait",
        "tests/independent-case-loop",
        "tests/missing-await-assertion",
        "visibility/prefer-private-symbol",
    ],
)
def test_test_quality_policy_is_available_for_planned_placement(
    tmp_path: Path, flag: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject: {{root_packages: [app]}}\nrules: {{{flag}: warning}}",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(
        ctx, resolve_target(ctx, "app/planned.py"), outcome.report
    )
    assert briefing.to_json()["rules"][flag] == "warning"
    assert briefing.to_json()["rule_details"][flag]["severity"] == "warning"
    visible = f"Rule: {flag}: warning" in render_briefing(briefing, ctx)
    assert visible == flag.startswith("visibility/")


def test_zero_patch_limit_is_visible_without_other_test_quality_flags(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\nrules: {tests/excess-patches: {severity: error, max: 0}}",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(
        ctx, resolve_target(ctx, "app/planned.py"), outcome.report
    )
    assert briefing.to_json()["test_policy"]["max_patches_per_test"] == 0
    assert "maximum patches 0;" in render_briefing(briefing, ctx)


def test_ordering_context_exposes_policy_for_a_planned_file(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\noverrides:\n  order:\n    match: app\n    style:\n      ordering:\n        constants_exempt: true\n    rules:\n      layout/definition-order: error\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(root, CheckOptions(select=("layout/definition-order",)))
    ctx = outcome.context

    briefing = build_briefing(
        ctx, resolve_target(ctx, "app/planned.py"), outcome.report
    )
    policy = briefing.to_json()["ordering_policy"]

    assert briefing.target.planned
    assert briefing.to_json()["rules"]["layout/definition-order"] == "error"
    assert policy["constants_exempt"]
    assert policy["class"] == [
        "class-attributes",
        "init",
        "dunders",
        "public",
        "private",
    ]
    assert "Definition ordering options" in render_briefing(briefing, ctx)


def test_private_module_convention_is_available_before_writing_a_file(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [app]}
            overrides:
              names: {match: app, style: {private_modules: forbid}}
        """,
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context

    briefing = build_briefing(
        ctx, resolve_target(ctx, "app/_planned.py"), outcome.report
    )

    assert briefing.target.planned
    assert briefing.to_json()["naming_policy"]["private_modules"]["policy"] == "forbid"
    assert briefing.to_json()["contracts"][0]["private_modules"] == "forbid"
    assert "private_modules: forbid" in render_briefing(briefing, ctx)


def test_positional_parameter_limit_is_available_before_editing(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [app]}
            overrides:
              signatures: {match: app, rules: {complexity/excess-positional-parameters: {max: 2}}}
        """,
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context

    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)

    assert briefing.to_json()["contracts"][0]["max_positional_parameters"] == 2
    assert "max_positional_parameters: 2" in render_briefing(briefing, ctx)


def test_module_import_policy_is_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\noverrides:\n  imports: {match: app, rules: {complexity/excess-module-imports: {severity: hint, max: 0}}, style: {module_import_exemptions: []}}\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)
    assert briefing.to_json()["contracts"][0]["max_module_imports"] == 0
    assert briefing.to_json()["contracts"][0]["module_import_exemptions"] == []
    assert "max_module_imports: 0" in render_briefing(briefing, ctx)
    assert "module_import_exemptions: none" in render_briefing(briefing, ctx)


def test_rule_origins_name_their_declaring_key_and_reason(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nproject: {root_packages: [app]}\nrules:\n"
                "  layout/definition-order: error\n"
                "  architecture/import-cycle: {severity: hint, reason: Legacy plugins.}\n"
            ),
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    text = render_briefing(
        build_briefing(ctx, resolve_target(ctx, "app"), outcome.report), ctx
    )
    assert (
        "Rule: layout/definition-order: error (smelt.yml: rules.layout/definition-order)"
        in text.splitlines()
    )
    assert (
        "Rule: architecture/import-cycle: hint "
        "(smelt.yml: rules.architecture/import-cycle); reason: Legacy plugins."
        in text.splitlines()
    )


def test_comprehension_limit_is_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\noverrides:\n  expressions: {match: app, rules: {complexity/excess-comprehension-steps: {max: 2}}}\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)
    assert briefing.to_json()["contracts"][0]["max_comprehension_loops"] == 2
    assert "max_comprehension_loops: 2" in render_briefing(briefing, ctx)


def test_constructor_limit_is_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\noverrides:\n  constructors: {match: app, rules: {complexity/excess-constructor-decisions: {max: 0}}}\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)
    assert briefing.to_json()["contracts"][0]["max_constructor_decisions"] == 0
    assert "max_constructor_decisions: 0" in render_briefing(briefing, ctx)


def test_private_definition_limit_is_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\noverrides:\n  definitions: {match: app, rules: {complexity/excess-private-definitions: {max: 0}}}\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)
    assert briefing.to_json()["contracts"][0]["max_private_definitions"] == 0
    assert "max_private_definitions: 0" in render_briefing(briefing, ctx)


def test_private_attribute_boundary_is_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\noverrides:\n  ownership: {match: app, style: {private_attribute_boundary: package}}\n",
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)
    assert briefing.to_json()["contracts"][0]["private_attribute_boundary"] == "package"
    assert "private_attribute_boundary: package" in render_briefing(briefing, ctx)


def test_dataclass_options_are_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [app]}
            overrides:
              records: {match: app, style: {dataclass_options: [slots, frozen, slots]}}
        """,
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context

    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)

    assert briefing.to_json()["contracts"][0]["dataclass_options"] == [
        "slots",
        "frozen",
    ]
    assert "dataclass_options: slots=True, frozen=True" in render_briefing(
        briefing, ctx
    )


def test_base_class_mapping_is_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [app]}
            overrides:
              models: {match: app, style: {bases: {pydantic.BaseModel: app.core.Options}}}
        """,
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context

    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)

    assert briefing.to_json()["contracts"][0]["bases"] == {
        "pydantic.BaseModel": "app.core.Options"
    }
    assert "bases: pydantic.BaseModel -> app.core.Options" in render_briefing(
        briefing, ctx
    )


def test_error_policy_is_available_before_editing(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [app]}
            overrides:
              errors:
                match: app
                style:
                  errors: {base: app.errors.AppError, allow: [TypeError, TypeError]}
              legacy: {match: app.legacy, style: {errors: {}}}
        """,
            "app/__init__.py": "",
            "app/legacy/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context

    briefing = build_briefing(ctx, resolve_target(ctx, "app"), outcome.report)
    lifted = build_briefing(ctx, resolve_target(ctx, "app.legacy"), outcome.report)

    assert briefing.to_json()["contracts"][0]["errors"] == {
        "base": "app.errors.AppError",
        "allow": ["TypeError"],
    }
    assert "errors: raise app.errors.AppError; allow TypeError" in render_briefing(
        briefing, ctx
    )
    assert "errors: none" in render_briefing(lifted, ctx)


def test_contracts_explain_existing_and_planned_placement(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
            version: 3
            project: {root_packages: [library]}
            architecture:
              shared: [library]
              packages:
                surface:
                  match: library
                  required: [api]
                  public: [api]
                  min_imports_to_bundle: 3
            overrides:
              surface:
                match: library
                style:
                  imports: {style: absolute}
        """,
            "library/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context

    briefing = build_briefing(
        ctx, resolve_target(ctx, "library/api.py"), outcome.report
    )
    private = build_briefing(
        ctx, resolve_target(ctx, "library/storage.py"), outcome.report
    )
    project = build_briefing(ctx, resolve_target(ctx, None), outcome.report)
    text = render_briefing(briefing, ctx)

    assert briefing.target.planned
    assert briefing.to_json()["contracts"][0]["target_public"] is True
    assert private.to_json()["contracts"][0]["target_public"] is False
    assert project.to_json()["contracts"][0]["package"] == "library"
    assert "Required: library.api" in text
    assert "Public: library.api" in text
    assert "Missing: library.api" in text
    assert briefing.to_json()["import_style"]["style"] == "absolute"
    assert "Bundling hint: from 3" in text
    assert "Import style: absolute" in text


@pytest.fixture(scope="module")
def outcome() -> CheckOutcome:
    return run_check(load_config(GATEWAY / "smelt.yml"), CheckOptions())


class TestResolveTarget:
    def test_existing_uncovered_source_has_an_actionable_briefing(
        self, tmp_path: Path
    ) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 3\nproject: {root_packages: [app], source_roots: [src]}\narchitecture:\n  layers:\n    domain: {path: domain}\n",
                "src/app/__init__.py": "",
                "src/app/domain/model.py": "",
                "src/client/api.py": "VALUE = 1\n",
            },
        )
        outcome = check(root)
        ctx = outcome.context

        briefing = build_briefing(
            ctx, resolve_target(ctx, "src/client/api.py"), outcome.report
        )

        assert briefing.coverage["status"] == "uncovered"
        assert "outside the analyzed packages" in briefing.boundary_policy
        assert "Select its package" in briefing.boundary_policy

    def test_planned_file_reports_policy_without_claiming_analysis(
        self, outcome: CheckOutcome
    ) -> None:
        ctx = outcome.context

        briefing = build_briefing(
            ctx,
            resolve_target(ctx, "src/gateway/features/voice/domain/planned.py"),
            outcome.report,
        )

        assert briefing.coverage["status"] == "planned"
        assert briefing.coverage["policy_status"] == "governed"
        assert briefing.target.planned

    def test_feature_name(self, outcome: CheckOutcome) -> None:
        target = resolve_target(outcome.context, "voice")

        assert (target.kind, target.feature) == ("feature", "voice")

    def test_planned_feature_uses_the_configured_layers(
        self, outcome: CheckOutcome
    ) -> None:
        ctx = outcome.context
        target = resolve_target(ctx, "src/gateway/features/payments/domain/payment.py")
        briefing = build_briefing(ctx, target, outcome.report)
        data = briefing.to_json()

        assert (data["feature"], data["module_kind"], data["layer"]) == (
            "payments",
            "feature",
            "domain",
        )
        assert data["coverage"]["policy_status"] == "governed"
        assert data["feature_planned"] is True
        assert data["cross_feature_policy"] is not None
        assert "payments" not in data["features"]
        assert "feature payments (planned), layer domain" in render_briefing(
            briefing, ctx
        )

    def test_planned_file_is_not_itself_a_feature_package(
        self, outcome: CheckOutcome
    ) -> None:
        ctx = outcome.context
        target = resolve_target(ctx, "src/gateway/features/payments.py")
        briefing = build_briefing(ctx, target, outcome.report)

        assert briefing.target.feature is None
        assert briefing.coverage["policy_status"] == "unclassified"
        assert briefing.to_json()["feature_planned"] is False

    def test_planned_feature_uses_the_member_pattern(self, tmp_path: Path) -> None:
        root = write_project(
            tmp_path,
            {
                "smelt.yml": "version: 3\nproject: {workspace: uv}\n",
                "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*"]\n',
                "services/api/smelt.yml": """
                    architecture:
                      features: {pattern: "api.features.{feature}"}
                      layers: {domain: {path: domain}}
                    """,
                "services/api/src/api/__init__.py": "",
                "services/api/src/api/features/__init__.py": "",
            },
        )
        outcome = check(root)
        target = resolve_target(
            outcome.context, "services/api/src/api/features/payments/domain/__init__.py"
        )
        briefing = build_briefing(outcome.context, target, outcome.report)

        assert briefing.target.module == "api.features.payments.domain"
        assert briefing.target.feature == "payments"
        assert briefing.layer == "domain"
        assert briefing.layers[0].package == "api.features.payments.domain"

    def test_source_file_path(self, outcome: CheckOutcome) -> None:
        target = resolve_target(
            outcome.context, "src/gateway/features/billing/domain/money.py"
        )

        assert (target.kind, target.feature, target.module) == (
            "module",
            "billing",
            "gateway.features.billing.domain.money",
        )

    def test_package_directory(self, outcome: CheckOutcome) -> None:
        target = resolve_target(outcome.context, "src/gateway/shared/")

        assert (target.kind, target.module) == ("package", "gateway.shared")

    def test_unknown_target_suggests_feature(self, outcome: CheckOutcome) -> None:
        with pytest.raises(TargetError, match=r'did you mean "voice"\?'):
            resolve_target(outcome.context, "voic")


class TestFeatureBriefing:
    def test_text_matches_architecture(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        briefing = build_briefing(ctx, resolve_target(ctx, "voice"), outcome.report)

        rendered = render_briefing(briefing, ctx)
        assert "Rule: architecture/forbidden-layer-dependency: error" in rendered
        architecture_text = (
            "\n".join(
                line for line in rendered.splitlines() if not line.startswith("Rule:")
            )
            + "\n"
        )
        assert architecture_text == (
            "Feature: voice   (gateway.features.voice)\n"
            "\n"
            "Policy: Layer and feature boundaries apply as configured; wiring and composition roots\n"
            "        have exceptions.\n"
            "Coverage: configured; complete policy assignment for 10 source files.\n"
            "Imports: direct only (indirect chains require architecture.import_graph.transitive: true)\n"
            "\n"
            "Layers:\n"
            "  domain         → (nothing)            third-party: only pydantic\n"
            "  application    → domain               third-party: not fastapi, sqlalchemy, dishka\n"
            "  infrastructure → domain, application  third-party: all allowed\n"
            "  presentation   → application          third-party: all allowed\n"
            "Cross-feature:    only application → application\n"
            "Shared:           gateway.shared (must not import features)\n"
            "Composition root: gateway.bootstrap, gateway.main\n"
            "\n"
            "Tests: no layout enforced\n"
            "\n"
            "Current violations: 5 errors (architecture/composition-root-leak, architecture/cross-feature-import, architecture/forbidden-layer-dependency)\n"
        )

    def test_json_counts_only_feature_violations(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        briefing = build_briefing(ctx, resolve_target(ctx, "billing"), outcome.report)

        data = briefing.to_json()
        assert data["violations"] == {
            "errors": 1,
            "warnings": 0,
            "hints": 0,
            "rules": ["architecture/import-cycle"],
        }
        assert data["layers"][0]["package"] == "gateway.features.billing.domain"

    def test_json_states_the_policy_as_fields(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        briefing = build_briefing(ctx, resolve_target(ctx, "billing"), outcome.report)

        data = briefing.to_json()

        assert data["imports"] == {
            "transitive": ctx.config.architecture.import_graph.transitive,
            "type_checking": "include",
            "cycles": list(ctx.config.architecture.import_graph.cycles),
            "type_checking_cycles": "include",
        }
        assert data["cross_feature_policy"] == {
            "default": "deny",
            "allow": [
                {
                    "source_feature": None,
                    "source_layer": "application",
                    "target_feature": None,
                    "target_layer": "application",
                }
            ],
        }
        assert outcome.report.coverage is not None
        assert data["policy_hash"] == outcome.report.coverage["policy_hash"]


class TestModuleBriefing:
    def test_marks_current_layer(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        target = resolve_target(
            ctx, "src/gateway/features/voice/application/session.py"
        )

        text = render_briefing(build_briefing(ctx, target, outcome.report), ctx)

        assert "Kind: feature voice, layer application\n" in text
        assert " *application    → domain" in text
        assert text.endswith(
            "Current violations: 2 errors (architecture/forbidden-layer-dependency)\n"
        )

    def test_shared_module_kind(self, outcome: CheckOutcome) -> None:
        ctx = outcome.context
        target = resolve_target(ctx, "src/gateway/shared/clock.py")

        text = render_briefing(build_briefing(ctx, target, outcome.report), ctx)

        assert "Kind: shared (importable by all features" in text


MIRRORED = {
    "smelt.yml": """
        version: 3
        project: {root_packages: [app]}
        architecture:
          features: {root: app.features}
          wiring: [app.features.*.infra.di]
          layers:
            domain: {path: domain}
            infra: {path: infra, may_depend_on: [domain], modules: [app.platform]}
        tests:
          layout: mirror
          mirror: "{root}/{path}/test_{module}.py"
    """,
    "app/__init__.py": "",
    "app/misc.py": "",
    "app/platform/__init__.py": "",
    "app/platform/orm.py": "",
    "app/features/__init__.py": "",
    "app/features/voice/__init__.py": "",
    "app/features/voice/domain/__init__.py": "",
    "app/features/voice/domain/call.py": "",
    "app/features/voice/infra/__init__.py": "",
    "app/features/voice/infra/di.py": "",
    "app/features/billing/__init__.py": "",
    "app/features/billing/domain/__init__.py": "",
    "tests/__init__.py": "",
}


def _briefing(tmp_path: Path, target: str) -> str:
    outcome = check(write_project(tmp_path, MIRRORED))
    ctx = outcome.context
    briefing = build_briefing(ctx, resolve_target(ctx, target), outcome.report)
    return render_briefing(briefing, ctx)


class TestMirroredProject:
    def test_feature_names_its_test_directory(self, tmp_path: Path) -> None:
        text = _briefing(tmp_path, "voice")

        assert "Wiring:           app.features.*.infra.di\n" in text
        assert (
            "Tests: mirror at tests/app/features/voice/<layer>/test_<module>.py" in text
        )

    def test_feature_without_wiring_hides_it(self, tmp_path: Path) -> None:
        assert "Wiring:" not in _briefing(tmp_path, "billing")

    def test_module_names_its_test_file(self, tmp_path: Path) -> None:
        text = _briefing(tmp_path, "app/features/voice/domain/call.py")

        assert "Tests: mirror at tests/app/features/voice/domain/test_call.py" in text

    def test_central_module(self, tmp_path: Path) -> None:
        text = _briefing(tmp_path, "app/platform/orm.py")

        assert "Kind: central module in layer infra (outside the features" in text

    def test_unclassified_module_lists_no_policy(self, tmp_path: Path) -> None:
        text = _briefing(tmp_path, "app/misc.py")

        assert "Layer and feature boundaries are not enforced for this module" in text
        assert "architecture/composition-root-leak" in text
        assert "architecture/import-cycle" in text
        assert "Layers:" not in text

    def test_wiring_exceptions_are_explicit(self, tmp_path: Path) -> None:
        outcome = check(write_project(tmp_path, MIRRORED))
        ctx = outcome.context
        target = resolve_target(ctx, "app.features.voice.infra.di")
        briefing = build_briefing(ctx, target, outcome.report)

        assert briefing.to_json()["is_wiring"] is True
        assert briefing.to_json()["central"] is False
        assert "May import across layers and features" in briefing.boundary_policy
        text = render_briefing(briefing, ctx)
        assert "this module may cross layer boundaries" in text
        assert "Cross-feature:    allowed (wiring/composition-root exception)" in text

    def test_central_json_explains_feature_restriction(self, tmp_path: Path) -> None:
        outcome = check(write_project(tmp_path, MIRRORED))
        ctx = outcome.context
        briefing = build_briefing(
            ctx, resolve_target(ctx, "app.platform"), outcome.report
        )

        data = briefing.to_json()
        assert data["central"] is True
        assert "must not import features" in data["boundary_policy"]
        assert data["cross_feature"] == "none (must not import features)"
        assert data["wiring"] == []

    def test_central_wiring_keeps_feature_import_prohibition(
        self, tmp_path: Path
    ) -> None:
        files = {
            **MIRRORED,
            "app/platform/di.py": "from app.features.voice.domain import call\n",
        }
        files["smelt.yml"] = files["smelt.yml"].replace(
            "wiring: [app.features.*.infra.di]",
            "wiring: [app.features.*.infra.di, app.platform.di]",
        )
        outcome = check(write_project(tmp_path, files))
        ctx = outcome.context
        briefing = build_briefing(
            ctx, resolve_target(ctx, "app.platform.di"), outcome.report
        )

        assert briefing.is_wiring is True
        assert briefing.central is True
        assert briefing.cross_feature == "none (must not import features)"
        assert "must not import features" in briefing.boundary_policy
        assert "architecture/shared-imports-feature" in briefing.violation_codes

    def test_composition_root_has_no_feature_pair_restrictions(
        self, tmp_path: Path
    ) -> None:
        files = {**MIRRORED, "app/main.py": ""}
        files["smelt.yml"] = files["smelt.yml"].replace(
            "wiring:", "composition_root: [app.main]\n          wiring:"
        )
        outcome = check(write_project(tmp_path, files))
        ctx = outcome.context
        briefing = build_briefing(ctx, resolve_target(ctx, "app.main"), outcome.report)

        assert briefing.module_kind is not None
        assert briefing.module_kind.value == "composition_root"
        assert "May import across layers and features" in briefing.boundary_policy
        assert "allowed" in (briefing.cross_feature or "")

    def test_unknown_target_lists_the_features(self, tmp_path: Path) -> None:
        outcome = check(write_project(tmp_path, MIRRORED))

        with pytest.raises(TargetError, match=r"; features: billing, voice$"):
            resolve_target(outcome.context, "nothing")


@pytest.mark.parametrize(
    ("target", "layers"),
    [
        ("users", ["domain", "application"]),
        ("packages/core/src/core/domain", ["domain", "infra"]),
    ],
)
def test_a_member_briefing_shows_the_member_architecture(
    tmp_path: Path, target: str, layers: list[str]
) -> None:
    outcome = check(write_project(tmp_path, MEMBER_ARCHITECTURES))

    briefing = build_briefing(
        outcome.context, resolve_target(outcome.context, target), outcome.report
    )

    assert [layer.name for layer in briefing.layers] == layers


def test_a_rule_from_an_installed_base_names_its_package_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = write_project(
        tmp_path / "site",
        {"house_policy/base.yml": "rules: {modeling/prefer-error-name: error}\n"},
    )
    monkeypatch.syspath_prepend(str(site))
    root = write_project(
        tmp_path / "project",
        {
            "smelt.yml": (
                "version: 3\nextends: [pkg:house_policy/base.yml]\n"
                "project: {root_packages: [app]}\n"
            ),
            "app/__init__.py": "",
        },
    )
    outcome = check(root)
    ctx = outcome.context
    briefing = build_briefing(
        ctx,
        resolve_target(ctx, "app/planned.py"),
        outcome.report,
        loaded=load_config(root / "smelt.yml"),
    )

    detail = briefing.to_json()["rule_details"]["modeling/prefer-error-name"]
    assert detail["source"] == "pkg:house_policy/base.yml"
    assert "(pkg:house_policy/base.yml: rules.modeling/prefer-error-name)" in (
        render_briefing(briefing, ctx)
    )
