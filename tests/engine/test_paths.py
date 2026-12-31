from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.engine.briefing import build_briefing
from smelt.engine.targets import resolve_target
from tests.helpers import (
    MEMBER_ARCHITECTURES,
    MEMBER_BOUNDARIES,
    check,
    guide,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path

SOURCES = {
    "app/__init__.py": "",
    "app/features/__init__.py": "",
    "app/features/billing/__init__.py": "",
    "app/features/billing/domain/__init__.py": "",
    "app/shared/__init__.py": "",
    "app/main.py": "",
}


def test_later_type_dispatch_policy_wins_a_tie(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\noverrides:\n  first: {match: app, style: {type_dispatch: {min_branches: 3}}}\n  second: {match: app, style: {type_dispatch: {min_branches: 4}}}",
            "app/__init__.py": "",
        },
    )
    outcome = check(tmp_path)
    ctx = outcome.context
    briefing = build_briefing(ctx, resolve_target(ctx, "app/model.py"), outcome.report)
    assert briefing.to_json()["type_dispatch_policy"]["min_branches"] == 4


def test_later_instance_assignment_policy_wins_a_tie(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject:\n  root_packages:\n  - app\noverrides:\n  first:\n    match: app\n    rules:\n      idioms/bundled-instance-assignment: on\n  second:\n    match: app\n    rules:\n      idioms/bundled-instance-assignment: 'off'\n",
            "app/__init__.py": "",
        },
    )
    assert "idioms/bundled-instance-assignment" not in {
        item["rule"] for item in guide(tmp_path, "app/model.py")["rules"]
    }


@pytest.mark.parametrize(
    ("pattern", "problem"),
    [
        pytest.param(
            "app.main",
            "matches a module but no package, and overrides apply to packages; "
            "to turn a rule off in one module, use an ignore entry with modules "
            "or paths and a reason",
            id="module",
        ),
        pytest.param("app.mian", "matches no analyzed package", id="unknown"),
    ],
)
def test_an_override_without_a_package_names_what_its_pattern_matches(
    tmp_path: Path, pattern: str, problem: str
) -> None:
    write_project(tmp_path, {**SOURCES, "smelt.yml": _override(pattern)})

    with pytest.raises(ConfigError) as caught:
        check(tmp_path)

    assert [str(issue) for issue in caught.value.issues] == [
        f'overrides.{pattern}.match: "{pattern}" {problem}'
    ]


def test_an_override_for_a_package_is_valid(tmp_path: Path) -> None:
    write_project(tmp_path, {**SOURCES, "smelt.yml": _override("app.shared")})

    contracts = check(tmp_path).context.contracts.resolved

    assert [contract.package for contract in contracts] == ["app.shared"]


def test_a_package_boundary_for_a_module_does_not_suggest_ignore(
    tmp_path: Path,
) -> None:
    config = (
        "version: 5\nproject: {root_packages: [app]}\n"
        "architecture: {packages: {entry: {match: app.main, public: [api]}}}\n"
    )
    write_project(tmp_path, {**SOURCES, "smelt.yml": config})

    with pytest.raises(ConfigError) as caught:
        check(tmp_path)

    assert [str(issue) for issue in caught.value.issues] == [
        'architecture.packages.entry.match: "app.main" matches a module but no package'
    ]


def _override(pattern: str) -> str:
    return (
        "version: 5\nproject: {root_packages: [app]}\noverrides:\n"
        f"  - match: {pattern}\n"
        "    rules: {complexity/excess-attribute-depth: off}\n"
    )


def _issues(tmp_path: Path, architecture: str, tests: str = "") -> list[str]:
    key = "feature_paths" if "features:" in architecture else "root_paths"
    config = (
        "version: 5\n"
        "project: {root_packages: [app]}\n"
        f"architecture:\n{architecture}"
        f"  layers: {{domain: []}}\n  {key}: {{domain: domain}}\n"
        f"{tests}"
    )
    write_project(tmp_path, {**SOURCES, "smelt.yml": config})
    with pytest.raises(ConfigError) as caught:
        check(tmp_path)
    return [str(issue) for issue in caught.value.issues]


class TestMissingPaths:
    def test_unknown_feature_in_specific_allowance(self, tmp_path: Path) -> None:
        issues = _issues(
            tmp_path,
            "  features: {root: app.features}\n"
            "  cross_feature: {allow: [{from: billng.domain, to: billing.domain}]}\n",
        )

        assert issues == [
            'architecture.cross_feature.allow[0].from: unknown feature "billng" '
            '(did you mean "billing"?)'
        ]

    def test_unknown_features_in_dependencies_and_exposes(self, tmp_path: Path) -> None:
        issues = _issues(
            tmp_path,
            "  features: {root: app.features}\n"
            "  cross_feature:\n"
            "    dependencies: {billng: [billing], billing: [billin]}\n"
            "    exposes: {billig: [domain]}\n",
        )

        assert issues == [
            f"architecture.cross_feature.{key}: unknown feature "
            f'"{name}" (did you mean "billing"?)'
            for key, name in (
                ("dependencies.billng", "billng"),
                ("dependencies.billing[0]", "billin"),
                ("exposes.billig", "billig"),
            )
        ]

    def test_mistyped_features_root(self, tmp_path: Path) -> None:
        issues = _issues(tmp_path, "  features: {root: app.featurez}\n")

        assert issues == [
            'architecture.features.root: package "app.featurez" does not exist '
            '(did you mean "app.features"?)'
        ]

    def test_missing_shared_and_composition_root(self, tmp_path: Path) -> None:
        issues = _issues(
            tmp_path,
            "  shared: [app.shard]\n  composition_root: [app.bootstrap]\n",
        )

        assert issues == [
            'architecture.shared[0]: module "app.shard" does not exist '
            '(did you mean "app.shared"?)',
            'architecture.composition_root[0]: module "app.bootstrap" does not exist',
        ]

    def test_wiring_pattern_without_match(self, tmp_path: Path) -> None:
        issues = _issues(tmp_path, "  wiring: [app.features.*.infrastructure.di]\n")

        assert issues == [
            'architecture.wiring[0]: "app.features.*.infrastructure.di" matches no module'
        ]

    def test_missing_test_root_with_mirror_layout(self, tmp_path: Path) -> None:
        issues = _issues(
            tmp_path,
            "  shared: [app.shared]\n",
            "tests: {layout: mirror}\n",
        )

        assert issues == ['project.test_roots[0]: directory "tests" does not exist']

    def test_missing_source_root(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                **SOURCES,
                "smelt.yml": (
                    "version: 5\n"
                    "project: {root_packages: [app], source_roots: [src, .]}\n"
                ),
            },
        )

        with pytest.raises(ConfigError) as caught:
            check(tmp_path)

        assert [str(issue) for issue in caught.value.issues] == [
            'project.source_roots[0]: directory "src" does not exist'
        ]

    def test_valid_config_passes(self, tmp_path: Path) -> None:
        write_project(
            tmp_path,
            {
                **SOURCES,
                "tests/__init__.py": "",
                "smelt.yml": (
                    "version: 5\n"
                    "project: {root_packages: [app]}\n"
                    "architecture:\n"
                    "  features: {root: app.features}\n"
                    "  shared: [app.shared]\n"
                    "  composition_root: [app.main]\n"
                    "  layers: {domain: []}\n  feature_paths: {domain: domain}\n"
                    "tests: {layout: mirror}\n"
                ),
            },
        )

        assert check(tmp_path).report.violations == ()


def test_a_layer_needs_a_package_below_the_layer_root(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            **SOURCES,
            "smelt.yml": """
            version: 5
            project: {root_packages: [app]}
            architecture:
              layer_root: app
              layers: {shard: [], main: [], store: []}
              layer_modules: {store: [app.features]}
            """,
        },
    )

    with pytest.raises(ConfigError) as caught:
        check(tmp_path)

    assert [str(issue) for issue in caught.value.issues] == [
        'architecture.layers.shard: module "app.shard" does not exist '
        '(did you mean "app.shared"?)'
    ]


def test_a_layer_kept_out_of_features_needs_its_central_package(tmp_path: Path) -> None:
    config = (
        "version: 5\nproject: {root_packages: [app]}\n"
        "architecture:\n  features: app.features\n"
        "  layers: {domain: [], events: []}\n"
        "  feature_paths: {events: null}\n"
    )
    write_project(tmp_path, {**SOURCES, "smelt.yml": config})

    with pytest.raises(ConfigError) as caught:
        check(tmp_path)

    assert [str(issue) for issue in caught.value.issues] == [
        'architecture.layers.events: module "app.events" does not exist '
        '(did you mean "app.features"?)'
    ]
    write_project(tmp_path, {"app/events.py": ""})
    assert check(tmp_path).report.violations == ()


def test_a_missing_member_module_names_the_member_file(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            **MEMBER_ARCHITECTURES,
            "services/api/smelt.yml": "architecture: {features: {root: api.features}, shared: [api.common]}\n",
        },
    )

    with pytest.raises(
        ConfigError, match=r'module "api\.common" does not exist'
    ) as caught:
        check(tmp_path)

    issue = caught.value.issues[0]
    assert issue.path == "architecture.shared[0]"
    assert (issue.source or "").endswith("services/api/smelt.yml")


@pytest.mark.parametrize(
    ("members", "location", "pattern"),
    [
        (
            "{'service/*': {may_depend_on: []}}",
            "architecture.members.service/*",
            "service/*",
        ),
        (
            "{'services/*': {may_depend_on: [packages/nope]}}",
            "architecture.members.services/*.may_depend_on[0]",
            "packages/nope",
        ),
    ],
)
def test_a_member_boundary_glob_must_match_a_member(
    tmp_path: Path, members: str, location: str, pattern: str
) -> None:
    write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": "version: 5\nproject: {workspace: uv, source_roots: [src]}\n"
            f"architecture: {{members: {members}}}\n",
        },
    )

    with pytest.raises(ConfigError, match="matches no workspace member") as caught:
        check(tmp_path)

    assert [
        (issue.path, issue.message.split(" matches")[0])
        for issue in caught.value.issues
    ] == [(location, f'"{pattern}"')]


def test_the_workspace_root_is_a_member_boundary_target(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": "version: 5\nproject: {workspace: uv, source_roots: [src]}\n"
            "architecture: {members: {'.': {may_depend_on: []}, 'packages/*': {may_depend_on: ['.']}}}\n",
        },
    )

    assert check(tmp_path).report.violations == ()
