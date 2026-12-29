from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.context import AnalysisContext
from smelt.config import ConfigError, load_config, parse_config
from tests.config.conftest import workspace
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
    with pytest.raises(ConfigError, match=r"docs\.budgets"):
        parse_config(
            {
                "version": 5,
                "project": {"root_packages": ["app"]},
                "docs": {"budgets": budgets},
            }
        )


def test_document_budgets_merge_across_bases(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "docs: {budgets: {README.md: 30, CONTRIBUTING.md: 20}}\n",
            "smelt.yml": """\
version: 5
extends: [base.yml]
project: {root_packages: [app]}
docs:
  budgets:
    README.md: 40
    'docs\\*.md': 10
""",
        },
    )

    config = load_config(tmp_path / "smelt.yml").config

    assert config.docs.budgets == {
        "README.md": 40,
        "CONTRIBUTING.md": 20,
        "docs/*.md": 10,
    }


def test_defaults_only_fill_missing_placement_and_external_policy() -> None:
    config, warnings = parse_config(
        {
            "version": 5,
            "project": {"root_packages": ["app", "other"]},
            "architecture": {
                "layer_root": "app",
                "default_third_party": "deny",
                "layers": {"core": [], "api": [], "db": ["core"]},
                "root_paths": {"db": "storage"},
                "layer_modules": {"api": ["app.web", "other.views"]},
                "third_party": {
                    "api": {"allow": ["fastapi"]},
                    "db": {"default": "allow", "deny": ["fastapi"]},
                },
            },
        }
    )

    assert not warnings
    layers = config.architecture.layers
    assert layers["core"].modules == ("app.core",)
    assert layers["core"].third_party.default == "deny"
    assert layers["api"].modules == ("app.web", "other.views")
    assert layers["api"].third_party.default == "deny"
    assert layers["api"].third_party.allow == ("fastapi",)
    assert layers["api"].may_depend_on == ()
    assert layers["db"].path == "storage"
    assert layers["db"].modules == ()
    assert layers["db"].third_party.default == "allow"
    assert layers["db"].third_party.deny == ("fastapi",)


def test_workspace_default_reaches_member_layers_after_composition(
    tmp_path: Path,
) -> None:
    root = workspace(
        tmp_path,
        {
            "base.yml": "architecture: {default_third_party: deny}\n",
            "smelt.yml": "version: 5\nextends: base.yml\nproject: {workspace: uv}\n",
            "services/api/smelt.yml": """\
architecture:
  layer_root: api
  layers:
    domain: []
    web: []
    cli: []
    adapter: []
  third_party:
    web: {allow: [httpx]}
    cli: {default: allow, deny: [httpx]}
    adapter: allow
""",
            "packages/core/smelt.yml": """\
architecture:
  default_third_party: allow
  layer_root: core
  layers:
    services: []
    domain: []
  third_party:
    domain: deny
""",
        },
    )

    loaded = load_config(root / "services/api/smelt.yml")
    assert loaded.member == "services/api"
    api = loaded.config.members["services/api"].architecture
    core = loaded.config.members["packages/core"].architecture
    assert api is not None
    assert core is not None
    assert api.layers["domain"].third_party.default == "deny"
    assert api.layers["web"].third_party.default == "deny"
    assert api.layers["web"].third_party.allow == ("httpx",)
    assert api.layers["cli"].third_party.default == "allow"
    assert api.layers["cli"].third_party.deny == ("httpx",)
    assert api.layers["adapter"].third_party.default == "allow"
    assert core.layers["services"].third_party.default == "allow"
    assert core.layers["domain"].third_party.default == "deny"


def test_workspace_default_rejects_incompatible_member_list(tmp_path: Path) -> None:
    root = workspace(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {workspace: uv}
architecture: {default_third_party: deny}
""",
            "services/api/smelt.yml": """\
architecture:
  layers:
    domain: []
  layer_modules:
    domain: [api.domain]
  third_party:
    domain: {deny: [httpx]}
""",
        },
    )

    with pytest.raises(ConfigError, match="default: allow") as caught:
        load_config(root / "smelt.yml")
    assert caught.value.source == "services/api/smelt.yml"
    assert caught.value.issues[0].path == "architecture.third_party.domain"


def test_feature_paths_and_grouped_edges_keep_their_direction(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 5
project: {root_packages: [app]}
architecture:
  features: {root: app.features, layer_paths: by_name}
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
        ({"default_third_party": "none"}, "allow or deny"),
        ({"layers": {"core": {"path": "core"}}}, "smelt config migrate"),
        ({"third_party": {"ghost": "allow"}}, "third_party.ghost"),
        ({"layer_modules": {"ghost": ["app"]}}, "layer_modules.ghost"),
        (
            {
                "features": {"root": "app.f", "layer_paths": "by_name"},
                "layers": {"api": [], "core": []},
                "feature_paths": {"api": "core"},
            },
            "feature_paths.api: duplicate layer path",
        ),
        (
            {"features": {"root": "app.f", "layer_paths": "automatic"}},
            "expected by_name",
        ),
        (
            {"layer_root": "app", "layers": {"core": []}, "third_party": {"core": []}},
            "third_party.core",
        ),
        ({"layers": {"core": []}, "root_paths": {"core": "."}}, "dotted layer path"),
        ({"layers": {"core": []}, "feature_paths": {"core": "core"}}, "use root_paths"),
        (
            {
                "features": {"root": "app.features"},
                "layers": {"core": []},
                "root_paths": {"core": "core"},
            },
            "use feature_paths",
        ),
        (
            {
                "layer_root": "app",
                "layers": {"core": []},
                "third_party": {"core": {"except": ["httpx"]}},
            },
            "except",
        ),
        (
            {
                "layer_root": "app",
                "default_third_party": "deny",
                "layers": {"core": []},
                "third_party": {"core": {"deny": ["httpx"]}},
            },
            "default: allow",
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
