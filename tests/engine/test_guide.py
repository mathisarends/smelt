from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from smelt.analysis import AnalysisError
from smelt.config import load_config
from smelt.engine.guide import write_guide
from tests.helpers import add_rules, add_sample_pack, guide, write_project

if TYPE_CHECKING:
    from pathlib import Path

POLICY = """\
version: 5
project: {root_packages: [app]}
architecture:
  layers:
    domain: []
    application: [domain]
  root_paths:
    domain: domain
    application: application
style:
  dataclass_options: [slots, frozen]
  reexports: alias
overrides:
  domain:
    match: app.domain
    rules: {complexity/excess-positional-parameters: {state: on, max: 1}}
tests: {layout: mirror}
"""

SOURCES = {
    "app/__init__.py": "",
    "app/domain/__init__.py": "",
    "app/domain/order.py": "",
    "app/application/__init__.py": "",
    "tests/__init__.py": "",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = write_project(tmp_path, {"smelt.yml": POLICY, **SOURCES})
    add_rules(
        root,
        {
            "complexity/excess-positional-parameters": "on",
            "tests/missing-outcome-check": "on",
            "modeling/anonymous-tuple-record": "on",
        },
    )
    return root


def _instructions(document: dict[str, Any], *, tests: bool = False) -> dict[str, str]:
    applies_to = "tests" if tests else "source"
    return {
        rule["rule"]: rule["instruction"]
        for rule in document["rules"]
        if rule["applies_to"] == applies_to
    }


def test_planned_module_guide_renders_the_governing_policy(project: Path) -> None:
    document = guide(project, "app/application/new_service.py")

    instructions = _instructions(document)
    assert document["layer"] == "application"
    assert instructions["architecture/forbidden-layer-dependency"] == (
        "From layer application, import only domain; reach other layers through a port"
    )
    assert instructions["complexity/excess-positional-parameters"] == (
        "Accept at most 5 positional parameters; make the rest keyword-only with *"
    )
    assert (
        instructions["modeling/missing-dataclass-option"]
        == "Declare dataclasses as @dataclass(slots=True, frozen=True)"
    )
    assert instructions["api/reexport-convention"] == (
        "Re-export in __init__.py with same-name aliases (from .x import A as A)"
    )


def test_guide_names_the_forbidden_directories(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 5\n"
                "project:\n"
                "  root_packages: [app]\n"
                "  forbidden_directories: [examples, demos]\n"
            ),
            "app/__init__.py": "",
        },
    )

    instructions = _instructions(guide(tmp_path, "."))

    assert instructions["layout/forbidden-directory"] == (
        "Do not create a directory named examples or demos"
    )


@pytest.mark.parametrize(
    ("path", "instruction"),
    [
        pytest.param(
            "app/features/orders/application/new.py",
            "From orders.application, import other features only through "
            "users.contracts or stock.contracts",
            id="exposed-layers-the-importer-may-use",
        ),
        pytest.param(
            "app/features/users/application/new.py",
            "From users.application, import no other feature",
            id="no-dependencies",
        ),
    ],
)
def test_guide_names_the_features_a_module_may_import(
    tmp_path: Path, path: str, instruction: str
) -> None:
    features = {
        f"app/features/{feature}/{layer}/__init__.py": ""
        for feature in ("orders", "users", "stock")
        for layer in ("contracts", "application", "presentation")
    }
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 5
                project: {root_packages: [app]}
                architecture:
                  features: app.features
                  layers:
                    contracts: []
                    application: [contracts]
                    presentation: [application, contracts]
                  cross_feature:
                    dependencies: {orders: [users, stock]}
                    exposes: {users: [contracts, presentation], stock: [contracts]}
            """,
            "app/__init__.py": "",
            "app/features/__init__.py": "",
            **{
                f"app/features/{f}/__init__.py": ""
                for f in ("orders", "users", "stock")
            },
            **features,
        },
    )

    instructions = _instructions(guide(root, path))

    assert instructions["architecture/cross-feature-import"] == instruction


@pytest.mark.parametrize(
    ("path", "instruction"),
    [
        pytest.param(
            "app/core/jobs/new.py",
            "Import app.plugins.spot only through app.plugins.spot",
            id="module-below-the-consumer",
        ),
        pytest.param(
            "app/core_tools/new.py",
            "Import a contracted package only through its public entry points",
            id="sibling-with-the-same-prefix",
        ),
    ],
)
def test_guide_names_the_entry_points_of_a_consumer_package(
    tmp_path: Path, path: str, instruction: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 6
                project: {root_packages: [app]}
                architecture:
                  packages:
                    - match: app.plugins.spot
                      public: [".", hooks]
                      public_by_consumer: {app.core: ["."]}
            """,
            "app/__init__.py": "",
            "app/core/__init__.py": "",
            "app/core/jobs/__init__.py": "",
            "app/core_tools/__init__.py": "",
            "app/plugins/__init__.py": "",
            "app/plugins/spot/__init__.py": "",
            "app/plugins/spot/hooks.py": "",
        },
    )

    instructions = _instructions(guide(root, path))

    assert instructions["api/forbidden-module-import"] == instruction


def test_guide_includes_enabled_pack_instructions(project: Path) -> None:
    add_sample_pack(project)
    add_rules(project, {"sample/missing-label": "on"})
    instructions = _instructions(guide(project, "app/application/routes.py"))
    assert "Add a label." in instructions["sample/missing-label"]


@pytest.mark.parametrize("full", [True, False])
def test_shared_guidance_preserves_package_limits(project: Path, *, full: bool) -> None:
    targets = ("app/domain/order.py", "app/domain/cart.py", "app/application/pay.py")
    out = write_guide(load_config(project / "smelt.yml"), project, targets, full=full)
    assert out.count("Declare dataclasses") == 1
    assert out.count("Accept at most 1 positional parameter") == 1
    assert "Accept at most 5 positional parameters" in out
    assert "tests/domain/test_cart.py" in out
    assert ("modeling/anonymous-tuple-record" in out) == full


def test_module_name_guides_use_the_matching_package_limit(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
rules:
  layout/duplicate-module-prefix: on
  layout/excess-module-name-parts: on
overrides:
  - match: app.domain
    rules:
      layout/excess-module-name-parts: {max: 1}
""",
            **SOURCES,
        },
    )
    local = _instructions(guide(root, "app/domain/order_entry.py"))
    assert "1 part" in local["layout/excess-module-name-parts"]
    assert "prefix" in local["layout/duplicate-module-prefix"]
    other = _instructions(guide(root, "app/application/service.py"))
    assert "2 parts" in other["layout/excess-module-name-parts"]


def test_boolean_guides_use_the_matching_package_limits(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
rules:
  complexity/excess-boolean-terms: on
  complexity/excess-boolean-nesting: on
overrides:
  - match: app.domain
    rules:
      complexity/excess-boolean-terms: {max: 3}
      complexity/excess-boolean-nesting: {max: 0}
""",
            **SOURCES,
        },
    )
    local = _instructions(guide(root, "app/domain/order.py"))
    assert "3 terms" in local["complexity/excess-boolean-terms"]
    assert "0 switches" in local["complexity/excess-boolean-nesting"]
    other = _instructions(guide(root, "app/application/service.py"))
    assert "5 terms" in other["complexity/excess-boolean-terms"]
    assert "1 switch" in other["complexity/excess-boolean-nesting"]


def test_branch_guide_uses_the_matching_package_limit(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
rules:
  complexity/excess-branch-statements: on
overrides:
  - match: app.domain
    rules:
      complexity/excess-branch-statements: {max: 1}
""",
            **SOURCES,
        },
    )
    local = _instructions(guide(root, "app/domain/order.py"))
    assert "at most 1 statement;" in local["complexity/excess-branch-statements"]
    other = _instructions(guide(root, "app/application/service.py"))
    assert "at most 10 statements;" in other["complexity/excess-branch-statements"]


def test_package_override_changes_the_instruction_for_its_modules(
    project: Path,
) -> None:
    instructions = _instructions(guide(project, "app/domain/order.py"))

    assert instructions["complexity/excess-positional-parameters"] == (
        "Accept at most 1 positional parameter; make the rest keyword-only with *"
    )
    assert (
        instructions["architecture/forbidden-layer-dependency"]
        == "From layer domain, import no other layer"
    )


def test_discriminator_guides_name_the_values_of_the_package(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nstyle: {discriminator_name: type, discriminator_position: first}\noverrides:\n  domain:\n    match: app.domain\n    style: {discriminator_name: kind, discriminator_position: last}\n",
            **SOURCES,
        },
    )

    domain = _instructions(guide(root, "app/domain/order.py"))
    other = _instructions(guide(root, "app/application/planned.py"))

    assert domain["modeling/discriminator-name-convention"] == (
        'Name the discriminator field of every union member kind, such as kind: Literal["started"]'
    )
    assert domain["modeling/misplaced-discriminator"] == (
        "Declare the discriminator of a union member as the last of its fields"
    )
    assert other["modeling/discriminator-name-convention"] == (
        'Name the discriminator field of every union member type, such as type: Literal["started"]'
    )
    assert other["modeling/misplaced-discriminator"] == (
        "Declare the discriminator of a union member as the first of its fields"
    )


@pytest.mark.parametrize(
    ("ordering", "before_public"),
    [
        ("{constants_first: true}", "type-vars, uppercase literal constants, public"),
        ("{constants_exempt: true}", "type-vars, public"),
    ],
)
def test_ordering_guide_places_constants_for_the_package(
    tmp_path: Path, ordering: str, before_public: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 5\nproject: {{root_packages: [app]}}\nrules: {{layout/definition-order: on}}\noverrides:\n  domain:\n    match: app.domain\n    style: {{ordering: {ordering}}}\n",
            **SOURCES,
        },
    )

    instruction = _instructions(guide(root, "app/domain/planned.py"))[
        "layout/definition-order"
    ]

    assert f"dunder-assignments, {before_public}, private" in instruction


def test_guide_lists_only_active_rules_that_apply(project: Path) -> None:
    document = guide(project, "app/application/new_service.py")

    names = {rule["rule"] for rule in document["rules"]}
    assert "modeling/anonymous-tuple-record" in names
    assert names.isdisjoint(
        {
            "typing/prefer-inline-type-parameters",
            "architecture/unknown-layer",
            "idioms/prefer-match-type-dispatch",
        }
    )


def test_source_guide_includes_the_mirrored_test_rules(project: Path) -> None:
    document = guide(project, "app/application/new_service.py")

    assert document["test_path"] == "tests/application/test_new_service.py"
    assert _instructions(document, tests=True)["tests/missing-outcome-check"] == (
        "Assert a concrete outcome in every test"
    )
    assert "tests/missing-outcome-check" not in _instructions(document)


def test_test_file_guide_lists_only_test_rules(project: Path) -> None:
    document = guide(project, "tests/application/test_new_service.py")

    assert document["target"]["kind"] == "test"
    assert document["target"]["planned"]
    assert document["rules"]
    assert all(rule["applies_to"] == "tests" for rule in document["rules"])


def test_test_import_guide_allows_absolute_paths_in_test_support(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 5
                project: {root_packages: [app], test_roots: [specs]}
                style: {imports: {style: relative, max_relative_level: 2}}
                """,
            "app/__init__.py": "",
            "specs/builders.py": "",
        },
    )

    rules = _instructions(guide(root, "specs/builders.py"), tests=True)
    assert rules["layout/import-style-convention"] == (
        "Use absolute imports or at most 2 dots in test imports"
    )


def test_test_guides_respect_exclusions_and_scoped_ignores(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 5
                project:
                  root_packages: [app]
                  test_roots: [specs]
                  exclude: {specs/generated/**: Generated code.}
                style: {docstrings: interfaces, comments: forbid}
                rules: {tests/private-access: on, layout/forbidden-nested-class: on}
                ignore:
                  - rule: layout/forbidden-comment
                    paths: [specs/fakes.py]
                    reason: Keep the upstream example.
                """,
            "app/__init__.py": "",
            "specs/fakes.py": "",
        },
    )

    assert guide(root, "specs/generated/fakes.py")["rules"] == []
    assert set(_instructions(guide(root, "specs/fakes.py"), tests=True)) == {
        "layout/forbidden-docstring",
        "layout/forbidden-nested-class",
    }
    assert set(_instructions(guide(root, "specs/conftest.py"), tests=True)) == {
        "layout/forbidden-comment",
        "layout/forbidden-docstring",
        "layout/forbidden-nested-class",
        "tests/private-access",
    }


@pytest.mark.parametrize(("tests", "listed"), [("allow", False), ("forbid", True)])
def test_test_guides_omit_nested_classes_that_tests_may_keep(
    tmp_path: Path, tests: str, listed: bool
) -> None:
    rule = "layout/forbidden-nested-class"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
                version: 6
                project: {{root_packages: [app]}}
                rules: {{{rule}: {{tests: {tests}}}}}
            """,
            "app/__init__.py": "",
            "app/service.py": "",
            "tests/conftest.py": "",
        },
    )

    assert rule in _instructions(guide(root, "app/service.py"))
    found = _instructions(guide(root, "tests/conftest.py"), tests=True)
    assert (rule in found) is listed


@pytest.mark.parametrize(
    ("python_version", "code", "instruction"),
    [
        (
            "3.14",
            "typing/forbidden-future-annotations",
            "Never write from __future__ import annotations",
        ),
        (
            "3.12",
            "typing/redundant-future-annotations",
            "Write from __future__ import annotations only when an annotation "
            "needs postponing",
        ),
    ],
)
def test_future_annotation_guide_follows_the_python_target(
    tmp_path: Path, python_version: str, code: str, instruction: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\n"
            f'project: {{root_packages: [app], python_version: "{python_version}"}}\n'
            "style: {future_annotations: when-needed}\n",
            "app/__init__.py": "",
        },
    )

    instructions = _instructions(guide(root, "app/new.py"))

    assert instructions[code] == instruction
    assert {
        "typing/forbidden-future-annotations",
        "typing/redundant-future-annotations",
    } - {code} & instructions.keys() == set()


def test_rendered_guide_lists_all_instructions_as_required(project: Path) -> None:
    rendered = write_guide(
        load_config(project / "smelt.yml"),
        project,
        ["app/application/new_service.py"],
        full=True,
    )

    assert rendered.startswith(
        "Guide: app.application.new_service (app/application/new_service.py) "
        "[planned]\nLayer: application\n"
    )
    required = rendered.index("Required:")
    assert "Expected:" not in rendered
    assert "Review (hints" not in rendered
    tests = rendered.index("Tests (tests/application/test_new_service.py)")
    assert required < tests
    assert (
        "  architecture/forbidden-layer-dependency  From layer application, import only domain;"
        in rendered
    )


@pytest.mark.parametrize(
    ("setting", "instruction"),
    [
        pytest.param(
            "on",
            "Keep one scenario per parametrized test and pass expectations as parameters",
            id="default",
        ),
        pytest.param(
            "{expected_values: true}",
            "Run the same checks for every case and pass conditional expected values beside their inputs",
            id="expected-values",
        ),
    ],
)
def test_case_guide_describes_the_enabled_review(
    tmp_path: Path, setting: str, instruction: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
                version: 5
                project: {{root_packages: [app]}}
                rules:
                  tests/parameter-dependent-branch: {setting}
                  tests/missing-case-id: {{max_string_length: 80}}
            """,
            **SOURCES,
        },
    )
    instructions = _instructions(guide(root, "tests/test_values.py"), tests=True)
    assert instructions["tests/parameter-dependent-branch"] == instruction
    assert "80 characters or bytes" in instructions["tests/missing-case-id"]
    assert "tests/redundant-parametrization" not in instructions


def test_inline_dictionary_guide(project: Path) -> None:
    add_rules(project, {"idioms/inline-dict-lookup": "on"})
    instructions = _instructions(guide(project, "app/application/display.py"))
    assert instructions["idioms/inline-dict-lookup"] == (
        "Name embedded lookup tables or extract a function that preserves evaluation order"
    )


def test_final_action_guide(project: Path) -> None:
    add_rules(project, {"idioms/prefer-explicit-else": "on"})
    instructions = _instructions(guide(project, "app/application/send.py"))
    assert instructions["idioms/prefer-explicit-else"] == (
        "Use an explicit else for the second of two final actions and remove the bare return"
    )


def test_the_core_refuses_an_unknown_target(project: Path) -> None:
    with pytest.raises(AnalysisError, match="unknown"):
        write_guide(load_config(project / "smelt.yml"), project, ["unknown"])


def test_unmirrored_test_guide_asks_for_no_mirrored_place(tmp_path: Path) -> None:
    config = POLICY.replace(
        "{layout: mirror}", "{layout: mirror, unmirrored: [tests/integration/**]}"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": config,
            **SOURCES,
            "tests/domain/test_order.py": "",
            "tests/integration/test_flow.py": "",
        },
    )

    mirrored = guide(tmp_path, "tests/domain/test_order.py")
    unmirrored = guide(tmp_path, "tests/integration/test_flow.py")

    assert "tests/misplaced-test" in {rule["rule"] for rule in mirrored["rules"]}
    assert "tests/misplaced-test" not in {rule["rule"] for rule in unmirrored["rules"]}
