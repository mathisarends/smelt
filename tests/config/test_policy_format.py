from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.context import AnalysisContext
from smelt.config import ConfigError, load_config, parse_config
from tests.helpers import write_project

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    "budgets",
    [
        pytest.param({"../README.md": 10}, id="parent-traversal"),
        pytest.param({"/README.md": 10}, id="absolute-path"),
        pytest.param({" ": 10}, id="blank-path"),
        pytest.param({"C:\\docs\\README.md": 10}, id="windows-drive"),
        pytest.param({"docs/": 10}, id="directory"),
        pytest.param({"README.md": -1}, id="negative-limit"),
        pytest.param({"docs/2[!4]*.md": 100}, id="unsupported-character-class"),
        pytest.param({"docs/{one,two}.md": 100}, id="unsupported-braces"),
        pytest.param({"README.md": True}, id="boolean-limit"),
        pytest.param({"README.md": "lots"}, id="text-limit"),
        pytest.param({"README.md": 1.5}, id="fractional-limit"),
        pytest.param(
            {"./README.md": 2, "README.md": 3}, id="duplicate-normalized-path"
        ),
    ],
)
def test_document_budgets_reject_invalid_limits_and_paths(
    budgets: dict[str, object],
) -> None:
    with pytest.raises(ConfigError, match=r"docs\.prose_budgets"):
        parse_config(
            {
                "version": 5,
                "project": {"root_packages": ["app"]},
                "docs": {"prose_budgets": budgets},
            }
        )


@pytest.mark.parametrize(
    "allow",
    [
        pytest.param(["../README.md"], id="parent-traversal"),
        pytest.param(["docs/{one,two}.md"], id="unsupported-braces"),
        pytest.param(["docs/{member}/README.md"], id="member-inside-path"),
        pytest.param(["{member}/{member}/README.md"], id="member-twice"),
        pytest.param(["{member}"], id="member-without-file"),
        pytest.param(["{member}/../README.md"], id="member-traversal"),
        pytest.param(["./README.md", "README.md"], id="duplicate-normalized-path"),
        pytest.param("README.md", id="text-instead-of-list"),
    ],
)
def test_permitted_documents_reject_invalid_globs(allow: object) -> None:
    with pytest.raises(ConfigError, match=r"docs\.allow"):
        parse_config(
            {
                "version": 5,
                "project": {"root_packages": ["app"]},
                "docs": {"allow": allow},
            }
        )


def test_renamed_document_budgets_name_the_new_option() -> None:
    with pytest.raises(ConfigError, match=r"renamed to docs\.prose_budgets"):
        parse_config(
            {
                "version": 5,
                "project": {"root_packages": ["app"]},
                "docs": {"budgets": {"README.md": 400}},
            }
        )


def test_document_budgets_merge_across_bases(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "docs: {prose_budgets: {README.md: 30, CONTRIBUTING.md: 20}}\n",
            "smelt.yml": """\
version: 5
extends: [base.yml]
project: {root_packages: [app]}
docs:
  prose_budgets:
    README.md: 40
    'docs\\*.md': 10
""",
        },
    )

    config = load_config(tmp_path / "smelt.yml").config

    assert config.docs.prose_budgets == {
        "README.md": 40,
        "CONTRIBUTING.md": 20,
        "docs/*.md": 10,
    }


def test_a_layer_sits_beside_its_name_until_a_setting_places_it() -> None:
    config, warnings = parse_config(
        {
            "version": 5,
            "project": {"root_packages": ["app", "other"]},
            "architecture": {
                "layer_root": "app",
                "layers": {"core": [], "api": [], "db": ["core"]},
                "root_paths": {"db": "storage"},
                "layer_modules": {"api": ["app.web", "other.views"]},
            },
        }
    )

    assert not warnings
    layers = config.architecture.layers
    assert [
        (binding.prefix, binding.layer)
        for binding in config.architecture.default_bindings()
    ] == [("app.core", "core"), ("app.api", "api"), ("app.db", "db")]
    assert layers["core"].modules == ()
    assert layers["api"].modules == ("app.web", "other.views")
    assert layers["api"].may_depend_on == ()
    assert layers["db"].path == "storage"
    assert layers["db"].modules == ()


def test_feature_paths_and_grouped_edges_keep_their_direction(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
architecture:
  features: app.features
  layers:
    contracts: []
    domain: []
    application: [domain]
  feature_paths:
    contracts: "."
  layer_modules:
    application: [app.platform]
  cross_feature:
    allow:
      orders.application: [catalog.domain, billing.domain]
""",
        },
    )
    architecture = load_config(tmp_path / "smelt.yml").config.architecture

    assert architecture.layers["contracts"].path == "."
    assert architecture.layers["domain"].path == "domain"
    assert architecture.layers["application"].path == "application"
    assert architecture.layers["application"].modules == ("app.platform",)
    assert architecture.cross_feature.labels() == [
        "orders.application -> catalog.domain",
        "orders.application -> billing.domain",
    ]


def test_null_keeps_a_layer_out_of_the_features(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "architecture:\n  feature_paths: {events: bus}\n",
            "smelt.yml": """\
version: 5
extends: base.yml
project: {root_packages: [app]}
architecture:
  features: app.features
  layers: {events: [], sandbox: [], service: [events]}
  feature_paths: {events: null, sandbox: null}
  layer_modules: {sandbox: [app.tools.sandbox]}
""",
        },
    )
    architecture = load_config(tmp_path / "smelt.yml").config.architecture

    assert {name: layer.path for name, layer in architecture.layers.items()} == {
        "events": None,
        "sandbox": None,
        "service": "service",
    }
    assert [
        (binding.prefix, binding.layer) for binding in architecture.required_bindings()
    ] == [("app.tools.sandbox", "sandbox"), ("app.events", "events")]


def test_extra_entries_extend_or_replace_after_composition(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """\
architecture:
  optional_imports:
    default_entries: [app, app.plugins]
    extras:
      models: {imports: [pydantic_ai]}
""",
            "smelt.yml": """\
version: 5
extends: base.yml
project:
  root_packages: [app]
  exclude:
    "build/**": Generated wheels.
architecture:
  optional_imports:
    extras:
      skills: {imports: [yaml], add_entries: [app, app.skills]}
      tests: {imports: [pytest], entries: [app.testing]}
""",
        },
    )
    config = load_config(tmp_path / "smelt.yml").config
    architecture = config.architecture

    assert architecture.optional_entries("models") == ["app", "app.plugins"]
    assert architecture.optional_entries("skills") == [
        "app",
        "app.plugins",
        "app.skills",
    ]
    assert architecture.optional_entries("tests") == ["app.testing"]
    assert config.project.model_dump()["exclude"] == (
        {"path": "build/**", "reason": "Generated wheels."},
    )


def test_targets_resolve_each_setting_by_specificity_then_order(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            "app/cli/__init__.py": "",
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
architecture:
  packages:
    - match: [app.api, app.cli]
      required: [models]
    - match: app.api
      public: ['.']
overrides:
  - match: [app.api, app.cli]
    style: {reexports: all, future_annotations: when-needed}
  - match: app.api
    style: {reexports: alias}
  - match: app.*
    style: {reexports: allow, private_modules: forbid}
  - match: '*.api'
    style: {private_modules: allow}
""",
        },
    )
    config = load_config(tmp_path / "smelt.yml").config
    contracts = AnalysisContext(tmp_path, config).contracts

    assert [p.match for p in config.architecture.packages.values()].count(
        "app.api"
    ) == 2
    cli = contracts.policy_for("app.cli", "reexports")
    api = contracts.policy_for("app.api", "reexports")
    future = contracts.policy_for("app.api", "future_annotations")
    private = contracts.policy_for("app.api", "private_modules")
    assert cli is not None
    assert cli.spec.reexports == "all"
    assert api is not None
    assert api.spec.reexports == "alias"
    assert future is not None
    assert future.spec.future_annotations == "when-needed"
    assert private is not None
    assert private.spec.private_modules == "allow"


@pytest.mark.parametrize(
    ("architecture", "message"),
    [
        ({"layer_root": "app/dir"}, "dotted package"),
        (
            {"layers": {"domain": []}},
            "root_paths, layer_modules or architecture.layer_root",
        ),
        (
            {"optional_imports": {"extras": {"tests": {"imports": ["pytest"]}}}},
            "at least one entry",
        ),
        ({"layers": {"core": {"path": "core"}}}, "smelt config migrate"),
        ({"layer_modules": {"ghost": ["app"]}}, "layer_modules.ghost"),
        (
            {
                "features": "app.f",
                "layers": {"api": [], "core": []},
                "feature_paths": {"api": "core"},
            },
            "feature_paths.api: duplicate layer path",
        ),
        (
            {"features": {"root": "app.f", "layer_paths": "by_name"}},
            "features place layers by name",
        ),
        ({"layers": {"core": []}, "root_paths": {"core": "."}}, "dotted layer path"),
        ({"layers": {"core": []}, "root_paths": {"core": None}}, "dotted layer path"),
        (
            {
                "features": {"pattern": "app.{feature}"},
                "layers": {"core": []},
                "feature_paths": {"core": None},
            },
            "feature_paths.core: null leaves this layer without modules",
        ),
        (
            {
                "features": "app.core",
                "layers": {"core": []},
                "feature_paths": {"core": None},
            },
            "set layer_modules.core",
        ),
        ({"layers": {"core": []}, "feature_paths": {"core": "core"}}, "use root_paths"),
        (
            {
                "features": {"root": "app.features"},
                "layers": {"core": []},
                "root_paths": {"core": "core"},
            },
            "use feature_paths",
        ),
        ({"packages": [{"match": []}]}, "non-empty list"),
        ({"cross_feature": {"allow": {"a.core": "b.core"}}}, "non-empty list"),
        ({"optional_import_entries": ["app"]}, "default_entries"),
        ({"optional_imports": {"old": {"imports": ["yaml"]}}}, "expected extras"),
        (
            {
                "optional_imports": {
                    "extras": {
                        "test": {"entries": ["app"], "add_entries": ["app.test"]}
                    }
                }
            },
            "choose entries",
        ),
    ],
)
def test_invalid_architecture_syntax_fails_before_checking(
    architecture: dict[str, object], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_config(
            {
                "version": 5,
                "project": {"root_packages": ["app"]},
                "architecture": architecture,
            }
        )
