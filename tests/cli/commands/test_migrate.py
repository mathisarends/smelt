from __future__ import annotations

import json
import textwrap
from typing import TYPE_CHECKING, Any

import pytest

from smelt import __version__
from smelt.cli import main
from smelt.config import load_config
from smelt.config.models import RuleOverride
from smelt.config.schema import schema_url
from smelt.config.strict_yaml import load_yaml
from tests.helpers import MEMBER_BOUNDARIES, add_packs, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


def _document(text: str) -> dict[str, Any]:
    document = load_yaml(text)
    assert isinstance(document, dict)
    return document


def test_migrate_previews_and_writes_a_mixed_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "smelt.yml"
    before = """# policy note
version: 1
project: {root_packages: [app]}
architecture:
  imports: {type_checking: ignore}
structure:
  contracts:
    api:
      match: app
      public: []  # closed API
      export_at: 3
      max_positional_parameters: 3
rules:
  no-base-class-prefix: warning  # legacy prefix policy
  no-base-class-suffix: error  # keep the suffix rationale
  information-hiding: warning
ignore:
  - rule: prefer-package-import
    paths: [app/tool.py]
    reason: "external tool"
"""
    path.write_text(before, encoding="utf-8")
    (tmp_path / "app").mkdir()
    (tmp_path / "app/__init__.py").touch()
    args = ["--config", str(path), "config", "migrate"]
    assert main(args) == 0
    preview = capsys.readouterr().out
    assert "+++ smelt.yml" in preview
    assert "Merged no-base-class-suffix" in preview
    assert (
        "Moved style.overrides.api.max_positional_parameters to "
        "style.overrides.api.rules.complexity/excess-positional-parameters.max."
        in preview
    )
    assert "Updated version 1 to version 3." in preview
    assert path.read_text(encoding="utf-8") == before

    assert main([*args, "--write"]) == 0
    after = path.read_text(encoding="utf-8")
    assert "# policy note" in after
    assert "# legacy prefix policy" in after
    assert "# keep the suffix rationale" in after
    assert "# closed API" in after
    data = _document(after)
    assert data["architecture"]["packages"]["api"] == {
        "match": "app",
        "public": [],
        "min_importers_to_export": 3,
    }
    assert data["version"] == 5
    assert data["overrides"]["api"] == {
        "match": "app",
        "rules": {"complexity/excess-positional-parameters": {"state": "on", "max": 3}},
    }
    assert data["architecture"]["import_graph"] == {"type_checking": "ignore"}
    assert data["rules"]["modeling/forbidden-class-affix"] == "on"
    assert data["rules"]["visibility/prefer-private-symbol"] == "on"
    assert data["ignore"][0]["rule"] == "api/prefer-facade-import"
    assert main([*args, "--write"]) == 0
    assert path.read_text(encoding="utf-8") == after


def test_unresolved_key_keeps_original_and_reports_location(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "smelt.yml"
    before = "version: 1\nstructure: {unknown_option: 2}\n"
    path.write_text(before, encoding="utf-8")
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2
    assert "style.unknown_option" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("version", [1, 2])
def test_migrate_moves_legacy_modules_to_their_layer(
    tmp_path: Path, version: int
) -> None:
    path = tmp_path / "smelt.yml"
    before = f"""version: {version}
project: {{root_packages: [app]}}
architecture:
  modules:
    app.cli: adapters  # command entry points
    app.http: adapters
  layers:
    adapters:
      path: adapters
      modules: [app.http]
"""
    write_project(tmp_path, {"smelt.yml": before, "app/__init__.py": ""})
    args = ["--config", str(path), "config", "migrate"]

    assert main(args) == 0
    assert path.read_text(encoding="utf-8") == before
    assert main([*args, "--write"]) == 0
    after = path.read_text(encoding="utf-8")
    assert "# command entry points" in after
    assert _document(after)["architecture"] == {
        "layers": {"adapters": []},
        "root_paths": {"adapters": "adapters"},
        "layer_modules": {"adapters": ["app.http", "app.cli"]},
    }
    assert main([*args, "--write"]) == 0
    assert path.read_text(encoding="utf-8") == after


def test_split_layer_settings_preserves_inherited_targets(tmp_path: Path) -> None:
    path = tmp_path / "smelt.yml"
    before = """version: 5
extends: base.yml
project: {root_packages: [app]}
architecture:
  layers:
    api: {third_party: {allow: [httpx]}}
"""
    write_project(
        tmp_path,
        {
            "smelt.yml": before,
            "app/__init__.py": "",
            "app/web/__init__.py": "",
            "app/features/__init__.py": "",
            "base.yml": """architecture:
  features: {root: app.features}
  default_third_party: deny
  layers:
    domain: {feature_path: domain}
    api:
      feature_path: presentation
      modules: [app.web]
      may_depend_on: [domain]  # import direction
""",
        },
    )
    args = ["--config", str(path), "config", "migrate"]
    assert main(args) == 0
    assert path.read_text(encoding="utf-8") == before
    assert main([*args, "--write"]) == 0
    after = path.read_text(encoding="utf-8")
    assert _document(after)["architecture"] == {
        "third_party": {"api": {"allow": ["httpx"]}}
    }
    assert "# import direction" in (tmp_path / "base.yml").read_text(encoding="utf-8")
    api = load_config(path).config.architecture.layers["api"]
    assert api.may_depend_on == ("domain",)
    assert api.modules == ("app.web",)
    assert api.path == "presentation"
    assert api.third_party.allow == ("httpx",)
    assert main([*args, "--write"]) == 0
    assert path.read_text(encoding="utf-8") == after


def test_migrate_preserves_layer_bindings_with_yaml_merges(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 2
                project: {root_packages: [app]}
                architecture:
                  <<: {modules: {app.http: domain}}
                  layers:
                    domain: &domain {path: domain}
                    api: {<<: *domain, path: api}
                """,
            "app/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    architecture = load_config(path).config.architecture
    assert architecture.layers["domain"].modules == ("app.http",)
    assert architecture.layers["api"].modules == ()


def test_migrate_preserves_layer_bindings_across_extends(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": """
                architecture:
                  modules:
                    app.retained: domain
                    app.reassigned: domain
                    app.runner: tooling
                  layers:
                    domain: {path: domain, modules: [app.base_only]}
                    api: {path: api}
                """,
            "middle.yml": """
                extends: base.yml
                architecture:
                  modules: {app.reassigned: api}
                """,
            "smelt.yml": """
                version: 2
                extends: middle.yml
                project: {root_packages: [app]}
                architecture:
                  modules: {app.client: domain}
                  layers:
                    domain: {modules: [app.child_only]}
                    tooling: {path: scripts}
                """,
            "app/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    architecture = load_config(path).config.architecture
    assert {
        binding.prefix: binding.layer for binding in architecture.module_bindings()
    } == {
        "app.retained": "domain",
        "app.reassigned": "api",
        "app.runner": "tooling",
        "app.client": "domain",
        "app.child_only": "domain",
    }
    assert _document((tmp_path / "base.yml").read_text(encoding="utf-8"))[
        "architecture"
    ]["layer_modules"]["domain"] == [
        "app.base_only",
        "app.retained",
        "app.reassigned",
    ]


def test_migrate_keeps_workspace_layer_assignments_with_their_owner(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"].replace(
                "version: 5", "version: 2"
            ),
            "packages/core/smelt.yml": """
                architecture:
                  layers: {domain: {path: model}}
                  modules: {core.model: domain}
                """,
            "services/api/smelt.yml": """
                architecture:
                  layers: {domain: {path: http}}
                  modules: {api.http: domain}
                """,
        },
    )
    path = tmp_path / "services/api/smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    config = load_config(path).config
    assert {
        name: member.architecture.layers["domain"].modules
        for name, member in config.members.items()
        if member.architecture is not None
    } == {"packages/core": ("core.model",), "services/api": ("api.http",)}


@pytest.mark.parametrize(
    ("layer", "message"),
    [("domain", "also maps to layer"), ("unknown", 'unknown layer "unknown"')],
)
def test_migrate_rejects_legacy_layer_conflicts_before_writing(
    tmp_path: Path, layer: str, message: str, *, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "architecture: {modules: {app.cli: api}}\n",
            "smelt.yml": f"""
                version: 2
                extends: base.yml
                project: {{root_packages: [app]}}
                architecture:
                  modules: {{app.cli: {layer}}}
                  layers:
                    domain: {{path: domain}}
                    api: {{modules: [app.cli]}}
                """,
            "app/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"
    base = tmp_path / "base.yml"
    before = (path.read_bytes(), base.read_bytes())

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2
    assert message in capsys.readouterr().err
    assert (path.read_bytes(), base.read_bytes()) == before


def test_migrate_keeps_a_comment_only_base(tmp_path: Path) -> None:
    comment = "# This base has no shared settings yet.\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 1\nextends: base.yml\nproject: {root_packages: [app]}\n",
            "base.yml": comment,
            "app/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert load_config(path).config.version == 5
    assert (tmp_path / "base.yml").read_text(encoding="utf-8") == comment


def test_migrate_keeps_a_rule_active_outside_its_local_exception(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 1
                project: {root_packages: [app]}
                style:
                  module_docstrings: require
                  overrides:
                    domain:
                      match: app.domain
                      rules: {layout/module-docstring-convention: off}
                """,
            "app/__init__.py": '"""Application package."""\n',
            "app/domain/__init__.py": "",
            "app/api.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert [(finding.code, finding.path) for finding in violations(tmp_path)] == [
        ("layout/module-docstring-convention", "app/api.py")
    ]


def test_migrate_keeps_a_policy_rule_when_removing_a_family_cap(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """
                version: 1
                project: {root_packages: [app]}
                architecture:
                  layers:
                    domain: {path: domain}
                    api: {path: api, may_depend_on: [domain]}
                rules: {architecture: hint}
                """,
            "app/__init__.py": "",
            "app/domain/__init__.py": "from app.api import handle\n",
            "app/api/__init__.py": "def handle(): pass\n",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert [finding.code for finding in violations(tmp_path)] == [
        "architecture/forbidden-layer-dependency"
    ]


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        ("{complexity: off}", []),
        ("{complexity: hint}", ["complexity/excess-positional-parameters"]),
        ("{ALL: off}", []),
    ],
)
@pytest.mark.parametrize("use_base", [False, True], ids=["root", "base"])
def test_migrate_preserves_broad_disables_for_a_moved_limit(
    tmp_path: Path, rules: str, expected: list[str], *, use_base: bool
) -> None:
    path = _limit_project(tmp_path, rules, use_base=use_base)
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert [
        finding.code
        for finding in violations(tmp_path)
        if finding.code == "complexity/excess-positional-parameters"
    ] == expected


@pytest.mark.parametrize("use_base", [False, True], ids=["root", "base"])
def test_migrate_leaves_an_ambiguous_limit_and_its_base_intact(
    tmp_path: Path, *, use_base: bool
) -> None:
    path = _limit_project(tmp_path, "{ALL: off, complexity: hint}", use_base=use_base)
    before = {p: p.read_bytes() for p in tmp_path.glob("*.yml")}
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2
    assert {p: p.read_bytes() for p in tmp_path.glob("*.yml")} == before


def _limit_project(tmp_path: Path, rules: str, *, use_base: bool) -> Path:
    root_setting = "extends: base.yml" if use_base else f"rules: {rules}"
    write_project(
        tmp_path,
        {
            "smelt.yml": f"""
                version: 1
                project: {{root_packages: [app]}}
                style: {{max_positional_parameters: 2}}
                {root_setting}
                """,
            "base.yml": f"rules: {rules}\n",
            "app/__init__.py": "def build(a, b, c): pass\n",
        },
    )
    return tmp_path / "smelt.yml"


def test_migrate_preserves_activation_for_a_scoped_limit(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {complexity/excess-positional-parameters: error}\n",
            "smelt.yml": """
                version: 1
                extends: base.yml
                project: {root_packages: [app]}
                style:
                  overrides:
                    domain:
                      match: app.domain
                      max_positional_parameters: 2
                """,
            "app/__init__.py": "",
            "app/domain/__init__.py": "def build(a, b, c): pass\n",
            "app/api.py": "def handle(a, b, c): pass\n",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    data = _document(path.read_text(encoding="utf-8"))
    assert data["overrides"]["domain"]["rules"] == {
        "complexity/excess-positional-parameters": {"max": 2}
    }
    assert [(finding.code, finding.path) for finding in violations(tmp_path)] == [
        ("complexity/excess-positional-parameters", "app/domain/__init__.py")
    ]


def test_migrate_converts_the_bases_and_members_of_a_workspace_together(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {
        **MEMBER_BOUNDARIES,
        "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"].replace("version: 5", "version: 1")
        + "extends: base.yml\n",
        "base.yml": "style: {max_module_imports: 12}\n",
        "services/api/smelt.yml": "version: 1\nstyle: {max_positional_parameters: 2}\n",
    }
    write_project(tmp_path, files)
    args = ["--config", str(tmp_path / "smelt.yml"), "config", "migrate"]

    assert main([*args, "--write"]) == 0

    output = capsys.readouterr().out
    assert "base.yml: Moved style.max_module_imports" in output
    assert "services/api/smelt.yml: Updated version 1 to version 3." in output
    assert _document((tmp_path / "base.yml").read_text(encoding="utf-8")) == {
        "rules": {"complexity/excess-module-imports": {"state": "on", "max": 12}}
    }
    assert _document(
        (tmp_path / "services/api/smelt.yml").read_text(encoding="utf-8")
    ) == {
        "version": 5,
        "rules": {"complexity/excess-positional-parameters": {"state": "on", "max": 2}},
    }
    assert load_config(tmp_path / "smelt.yml").config.version == 5


def test_review_v3_is_read_only_even_when_there_are_no_conflicts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = "version: 2\nproject: {root_packages: [app]}\nrules: {FWK003: warning, FWK004: on}\n"
    source = "import os  # smelt: ignore[imports/prefer-package-import] -- Example\n"
    write_project(tmp_path, {"smelt.yml": config, "app/__init__.py": source})
    path = tmp_path / "smelt.yml"
    args = ["--config", str(path), "config", "migrate", "--review-v3"]
    assert main(args) == 0
    output = capsys.readouterr().out
    assert "fastapi-canon/contract-in-router: on" in output
    assert (
        "app/__init__.py:1: imports/prefer-package-import -> api/prefer-facade-import"
        in output
    )
    assert main([*args, "--write"]) == 2
    assert "--write" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == config
    assert (tmp_path / "app/__init__.py").read_text(encoding="utf-8") == source


def test_review_v3_reports_all_required_decisions_and_leaves_valid_v2_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = "version: 2\nproject: {root_packages: [app]}\nrules: {VIS009: warning, TYP011: error}\n"
    write_project(tmp_path, {"smelt.yml": config, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    assert main(["--config", str(path), "config", "migrate", "--review-v3"]) == 1
    output = capsys.readouterr().out
    assert "visibility/prefer-private-symbol" in output
    assert "typing/implicit-keyword-contract" in output
    assert path.read_text(encoding="utf-8") == config


@pytest.mark.parametrize(
    ("version", "selector", "enabled"),
    [
        (2, "CPX002", "warning"),
        (4, "complexity/inline-call-argument", "error"),
        (5, "complexity/inline-call-argument", "on"),
    ],
)
def test_migrate_splits_call_arguments(
    tmp_path: Path, version: int, selector: str, enabled: str
) -> None:
    path = tmp_path / "smelt.yml"
    config = f"""\
version: {version}
project: {{root_packages: [app]}}
rules: {{{selector}: {enabled}}}
ignore:
  - rule: {selector}
    paths: [app/legacy.py]
    reason: Preserve evaluation order
"""
    write_project(
        tmp_path, {"smelt.yml": config, "app/__init__.py": "", "app/legacy.py": ""}
    )
    args = ["--config", str(path), "config", "migrate"]
    assert main(args) == 0
    assert path.read_text(encoding="utf-8") == config
    assert main([*args, "--write"]) == 0
    migrated = path.read_text(encoding="utf-8")
    document = _document(migrated)
    rules = {
        "complexity/inline-await-argument",
        "complexity/inline-aggregate-argument",
        "complexity/inline-comprehension-argument",
        "complexity/inline-conditional-argument",
    }
    assert document["rules"] == dict.fromkeys(rules, "on")
    assert {item["rule"] for item in document["ignore"]} == rules
    assert all(
        item["paths"] == ["app/legacy.py"]
        and item["reason"] == "Preserve evaluation order"
        for item in document["ignore"]
    )
    assert main([*args, "--write"]) == 0
    assert path.read_text(encoding="utf-8") == migrated


def test_migrate_splits_disabled_override_but_preserves_reason(tmp_path: Path) -> None:
    path = tmp_path / "smelt.yml"
    config = """\
version: 5
project: {root_packages: [app]}
overrides:
  - match: app.bridge
    rules:
      complexity/inline-call-argument: {state: off, reason: Generated client}
"""
    write_project(
        tmp_path,
        {"smelt.yml": config, "app/__init__.py": "", "app/bridge/__init__.py": ""},
    )
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0
    rules = _document(path.read_text(encoding="utf-8"))["overrides"][0]["rules"]
    assert len(rules) == 4
    assert rules["complexity/inline-aggregate-argument"] == {
        "state": "off",
        "reason": "Generated client",
    }
    assert all(rule["state"] == "off" for rule in rules.values())


def test_split_refuses_to_overwrite_an_explicit_rule(tmp_path: Path) -> None:
    path = tmp_path / "smelt.yml"
    config = """\
version: 5
project: {root_packages: [app]}
rules:
  complexity/inline-call-argument: on
  complexity/inline-conditional-argument: off
"""
    write_project(tmp_path, {"smelt.yml": config, "app/__init__.py": ""})
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2
    assert path.read_text(encoding="utf-8") == config


def test_review_rejects_retired_filters_before_resolving_their_scope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = "version: 2\nproject: {root_packages: [app]}\nstyle: {call_argument_kinds: [await]}\n"
    write_project(tmp_path, {"smelt.yml": config, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    assert main(["--config", str(path), "config", "migrate", "--review-v3"]) == 2
    error = capsys.readouterr().err
    assert "call_argument_kinds was removed" in error
    assert "complexity/inline-await-argument" in error
    assert path.read_text(encoding="utf-8") == config


@pytest.mark.parametrize(
    "policy",
    [
        "rules: {VIS009: warning}",
        "rules: {TYP011: warning, IDM011: off}",
        "ignore: [{rule: LAY003, paths: [app/tool.py], reason: generated}]",
        "rules: {visibility: off}",
    ],
)
def test_write_preserves_original_when_merging_needs_a_decision(
    tmp_path: Path, policy: str
) -> None:
    source = f"version: 2\nproject: {{root_packages: [app]}}\n{policy}\n"
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2
    assert path.read_text(encoding="utf-8") == source


def test_v2_upgrade_merges_enabled_rules_and_moves_parameters(tmp_path: Path) -> None:
    source = """version: 2
project: {root_packages: [app]}
rules: {TYP011: warning, IDM011: error}
style:
  anonymous_dict_min_keys: 4
  overrides:
    domain:
      match: app.domain
      imports: {style: relative, max_relative_level: 2}
tests: {repeated_cleanup: {min_tests: 2}}
"""
    write_project(
        tmp_path,
        {"smelt.yml": source, "app/__init__.py": "", "app/domain/__init__.py": ""},
    )
    path = tmp_path / "smelt.yml"
    args = ["--config", str(path), "config", "migrate"]
    assert main(args) == 0
    assert path.read_text(encoding="utf-8") == source
    assert main([*args, "--write"]) == 0
    upgraded = path.read_bytes()
    data = _document(upgraded.decode())
    assert data["version"] == 5
    assert data["rules"] == {
        "typing/implicit-keyword-contract": "on",
        "modeling/anonymous-dict-return": {"min_keys": 4},
        "tests/inline-cleanup": {"repeated_cleanup": {"min_tests": 2}},
    }
    assert data["overrides"]["domain"]["style"]["imports"]["max_relative_level"] == 2
    assert main([*args, "--write"]) == 0
    assert path.read_bytes() == upgraded


def test_v2_upgrade_keeps_merge_keys_of_package_policies(tmp_path: Path) -> None:
    source = """version: 2
project: {root_packages: [app]}
style:
  overrides:
    base: &base
      match: app
      private_modules: forbid
      rules: &rules {complexity/excess-comprehension-loops: error}
    api: {<<: *base, match: app.api, imports: absolute}
    jobs:
      <<: *base
      match: app.jobs
      rules: {<<: *rules, IMP004: warning}
"""
    write_project(
        tmp_path,
        {
            "smelt.yml": source,
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            "app/jobs/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    text = path.read_text(encoding="utf-8")
    assert text.count("<<:") == 4
    overrides = load_config(path).config.overrides
    assert overrides["jobs"].style.private_modules == "forbid"
    assert set(overrides["jobs"].rules) == {
        "complexity/excess-comprehension-steps",
        "api/prefer-facade-import",
    }
    api = overrides["api"].style
    assert api.private_modules == "forbid"
    assert api.imports is not None
    assert api.imports.style == "absolute"


def test_migration_errors_name_the_file_they_come_from(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nextends: base.yml\nproject: {root_packages: [app]}\n",
            "base.yml": "suppressions: {require_reason: false}\n",
            "app/__init__.py": "",
        },
    )

    assert main(["--config", str(tmp_path / "smelt.yml"), "config", "migrate"]) == 2

    assert "invalid configuration in base.yml" in capsys.readouterr().err


def test_migration_never_expands_a_legacy_ignore_in_a_v3_file(tmp_path: Path) -> None:
    source = """version: 3
project: {root_packages: [app]}
ignore: [{rule: VIS009, paths: [app/tool.py], reason: plugin}]
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2
    assert path.read_text(encoding="utf-8") == source


def test_moved_parameters_keep_their_v2_selector_during_review(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """version: 2
project: {root_packages: [app]}
rules: {TYP009: warning, TST013: warning, TST014: off, TST018: error}
style:
  anonymous_dict_min_keys: 4
  overrides:
    domain:
      match: app.domain
      rules: {typing/anonymous-dict-type: hint}
      anonymous_dict_min_keys: 5
tests:
  skip_reason_pattern: 'PROJ-'
  duplicate_test_double_min_modules: 3
  repeated_cleanup: {min_tests: 2}
"""
    write_project(
        tmp_path,
        {
            "smelt.yml": source,
            "app/__init__.py": "",
            "app/domain/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"
    args = ["--config", str(path), "config", "migrate"]
    assert main([*args, "--review-v3"]) == 0
    review = capsys.readouterr().out
    assert "TYP009 -> modeling/anonymous-dict-return" in review
    assert "TST014 -> tests/duplicate-test-double" in review
    assert path.read_text(encoding="utf-8") == source
    assert main([*args, "--write"]) == 0
    config = load_config(path).config
    assert config.structure.anonymous_dict_min_keys == 4
    assert config.structure.contracts["domain"].anonymous_dict_min_keys == 5
    assert config.tests.skip_reason_pattern == "PROJ-"
    assert config.tests.duplicate_test_double_min_modules == 3
    assert config.tests.repeated_cleanup is not None
    assert config.tests.repeated_cleanup.min_tests == 2
    assert config.rules["tests/duplicate-test-double"] == RuleOverride(
        state="off", min_modules=3
    )
    assert config.rules["modeling/anonymous-dict-return"] == RuleOverride(
        state="on", min_keys=4
    )


def test_merged_rule_name_accepts_the_wider_scope_of_an_exception(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = """version: 2
project: {root_packages: [app]}
ignore: [{rule: LAY003, paths: [app/_tool.py], reason: Generated}]
"""
    source = "value = 1  # smelt: ignore[VIS009] -- Plugin API\n"
    write_project(tmp_path, {"smelt.yml": config, "app/__init__.py": source})
    path = tmp_path / "smelt.yml"
    args = ["--config", str(path), "config", "migrate"]

    assert main([*args, "--write"]) == 2
    error = capsys.readouterr().err
    assert "write layout/module-name-convention to accept that scope" in error
    assert "write visibility/prefer-private-symbol to accept that scope" in error

    path.write_text(
        config.replace("LAY003", "layout/module-name-convention"), encoding="utf-8"
    )
    (tmp_path / "app/__init__.py").write_text(
        source.replace("VIS009", "visibility/prefer-private-symbol"), encoding="utf-8"
    )
    assert main([*args, "--write"]) == 0
    [entry] = _document(path.read_text(encoding="utf-8"))["ignore"]
    assert entry["rule"] == "layout/module-name-convention"


def test_migrate_converts_selectors_retired_before_the_last_v2_release(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """version: 2
project: {root_packages: [app]}
rules: {modeling/forbidden-base-class-affix: error, complexity/constructor-logic: hint}
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0, (
        capsys.readouterr().err
    )
    assert _document(path.read_text(encoding="utf-8"))["rules"] == {
        "modeling/forbidden-class-affix": "on",
        "complexity/excess-constructor-decisions": "on",
    }


def test_migrate_converts_empty_baselines_and_keeps_recorded_ones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nproject: {root_packages: [app]}\ndebt: debt.json\n",
            "app/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"
    debt = tmp_path / "debt.json"
    args = ["--config", str(path), "config", "migrate"]
    recorded = (
        '{"version": 2, "violations": [{"rule": "ARC001", "fingerprints": ["0a1b"]}]}'
    )
    debt.write_text(recorded, encoding="utf-8")

    assert main([*args, "--write"]) == 2
    assert "the findings in debt.json cannot be converted" in capsys.readouterr().err
    assert debt.read_text(encoding="utf-8") == recorded

    empty = '{\n  "version": 2,\n  "violations": []\n}\n'
    debt.write_text(empty, encoding="utf-8")
    assert main(args) == 0
    assert (
        "debt.json: Updated the empty baseline to version 3." in capsys.readouterr().out
    )
    assert debt.read_text(encoding="utf-8") == empty

    assert main([*args, "--write"]) == 0
    assert debt.read_text(encoding="utf-8") == empty.replace("2", "3")
    assert main(["--config", str(path), "check"]) == 0


def test_migrate_updates_the_editor_schema_with_the_version(tmp_path: Path) -> None:
    modeline = "# yaml-language-server: $schema={}\n"
    policy = "version: 2\nproject: {root_packages: [app]}\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": modeline.format(schema_url("0.23.0")) + policy,
            "app/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    expected = modeline.format(schema_url(__version__))
    assert path.read_text(encoding="utf-8").startswith(expected)


def test_removing_a_rule_preserves_whitespace_in_unrelated_ignores(
    tmp_path: Path,
) -> None:
    policy = (
        "version: 5\n"
        "project: {root_packages: [app]}\n"
        "ignore:\n"
        "  - rule: api/misplaced-dunder-all\n"
        "    paths: [app/models/albums.py, app/models/audiobooks.py, "
        "app/models/episodes.py, app/models/shows.py]\n"
        "    reason: These modules expose a compatibility layer for the old "
        "public API until the next major release.\n"
        "  - rule: api/reexport-only-module\n"
        "    paths: [app/api.py]\n"
        "    reason: |-\n"
        "      This import path is public.  \n"
        "      See the API guide.\n"
    )
    removed = "rules:\n  pydantic/forbidden-settings-default: off\n"
    write_project(tmp_path, {"smelt.yml": policy + removed, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert path.read_text(encoding="utf-8") == policy + "rules: {}\n"


def test_migrate_keeps_blank_lines_of_a_crlf_file(tmp_path: Path) -> None:
    source = (
        "version: 2\n\nproject:\n  root_packages: [app]\n\nrules:\n  IMP004: warning\n"
    )
    write_project(tmp_path, {"app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    path.write_bytes(source.replace("\n", "\r\n").encode())

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    expected = (
        source.replace("version: 2", "version: 5")
        .replace("warning", "on")
        .replace("IMP004", "api/prefer-facade-import")
    )
    assert path.read_bytes() == expected.replace("\n", "\r\n").encode()


def test_v5_preview_and_write_drop_retired_rules_and_ignores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """\
version: 4
project: {root_packages: [app]}
rules:
  layout/missing-interface-docstring: error
  typing/prefer-self-return: error
ignore:
  - {rule: layout/missing-interface-docstring, paths: [app/api.py], reason: Generated.}
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    args = ["config", "migrate", "--config", str(path)]
    assert main([*args, "--review-v5"]) == 0
    preview = capsys.readouterr().out
    assert "Binding rules preview" in preview
    assert "Removed rules.layout/missing-interface-docstring" in preview
    assert "only repeats the signature" in preview
    assert path.read_text(encoding="utf-8") == source
    assert main([*args, "--write"]) == 0
    migrated = _document(path.read_text(encoding="utf-8"))
    assert migrated["rules"] == {"typing/prefer-self-return": "on"}
    assert migrated["ignore"] == []


def test_refused_v5_migration_never_reports_success_or_a_diff(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """\
version: 4
project: {root_packages: [app]}
rules: {layout/typo: error}
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    assert main(["config", "migrate", "--config", str(path), "--write"]) == 2
    output = capsys.readouterr()
    assert "layout/typo" in output.err
    assert "Updated version" not in output.out
    assert "+++ smelt.yml" not in output.out
    assert path.read_text(encoding="utf-8") == source


def test_migrate_deletes_a_removed_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """version: 2
project: {root_packages: [app]}
rules:
  TST012: warning  # review modules without tests
  CPX001: warning
ignore:
  - {rule: TST012, paths: [app/ports.py], reason: Covered elsewhere.}
  - {rule: CPX001, paths: [app/ports.py], reason: Generated client.}
"""
    write_project(
        tmp_path,
        {
            "smelt.yml": source,
            "app/__init__.py": "",
            "app/ports.py": "PORT = 1  # smelt: ignore[TST012] -- Covered elsewhere.\n",
        },
    )
    path = tmp_path / "smelt.yml"
    args = ["--config", str(path), "config", "migrate"]

    assert main([*args, "--review-v3"]) == 0
    capsys.readouterr()
    assert main([*args, "--write"]) == 0

    migrated = _document(path.read_text(encoding="utf-8"))
    kept = "complexity/excess-attribute-depth"
    assert migrated["rules"] == {kept: "on"}
    assert [entry["rule"] for entry in migrated["ignore"]] == [kept]
    removed = [
        line.split(":", maxsplit=1)[0]
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("Removed")
    ]
    assert removed == [
        "Removed rules.TST012",
        "Removed the ignore entry for TST012",
    ]


@pytest.mark.parametrize(
    ("overrides", "kept"),
    [
        (
            [
                {"match": "app", "rules": {"FWK005": "off"}},
                {"match": "app.api", "rules": {"TST012": "off", "ALL": "off"}},
                {
                    "match": "app.core",
                    "style": {"reexports": "allow"},
                    "rules": {"FWK005": "off"},
                },
            ],
            [
                {"match": "app.api", "rules": {"ALL": "off"}},
                {"match": "app.core", "style": {"reexports": "allow"}, "rules": {}},
            ],
        ),
        ({"app": {"match": "app", "rules": {"FWK005": "off"}}}, {}),
    ],
    ids=["list", "named"],
)
def test_migrate_deletes_an_override_that_only_set_a_removed_rule(
    tmp_path: Path, overrides: object, kept: object
) -> None:
    policy = {
        "version": 5,
        "project": {"root_packages": ["app"]},
        "overrides": overrides,
    }
    write_project(
        tmp_path,
        {
            "smelt.yml": json.dumps(policy),
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            "app/core/__init__.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert _document(path.read_text(encoding="utf-8"))["overrides"] == kept
    assert main(["--config", str(path), "check"]) == 0


def test_migrate_empties_commented_sections_of_a_removed_rule(tmp_path: Path) -> None:
    source = """version: 5
project: {root_packages: [app]}
rules:
  # Settings may have defaults.
  FWK005: off
overrides:
  # The port never changes.
  - match: app
    rules:
      # Not here either.
      FWK005: off
ignore:
  # The host never changes.
  - rule: FWK005
    paths: [app/__init__.py]
    reason: Same host everywhere.
tests: {layout: mirror}
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert path.read_text(encoding="utf-8") == (
        "version: 5\nproject: {root_packages: [app]}\n"
        "rules: {}\noverrides: []\nignore: []\ntests: {layout: mirror}\n"
    )


_RENAMED_POLICY = """# yaml-language-server: $schema={schema}
version: 5
project: {{root_packages: [app]}}

rules:
    # Credentials stay masked.
    "{masked}": on  # every package
overrides:
    - match: app
      rules: {{{model}: off}}
ignore:
- rule: {masked}
  paths: [app/legacy.py]
  reason: Removed with the old API.
"""


def test_migrate_renames_rules_of_a_current_policy_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _RENAMED_POLICY.format(
        schema=schema_url("0.26.0"),
        masked="frameworks/prefer-secret-type",
        model="frameworks/prefer-pydantic-model",
    )
    write_project(
        tmp_path, {"smelt.yml": before, "app/__init__.py": "", "app/legacy.py": ""}
    )
    path = tmp_path / "smelt.yml"
    args = ["--config", str(path), "config", "migrate"]

    assert main(args) == 0
    assert (
        "Renamed frameworks/prefer-secret-type to pydantic/prefer-secret-type."
        in capsys.readouterr().out
    )
    assert path.read_text(encoding="utf-8") == before
    assert main([*args, "--write"]) == 0

    assert path.read_text(encoding="utf-8") == _RENAMED_POLICY.format(
        schema=schema_url(__version__),
        masked="pydantic/prefer-secret-type",
        model="pydantic/prefer-model",
    )
    capsys.readouterr()
    assert main(args) == 0
    assert "already uses the current keys" in capsys.readouterr().out


def test_migrate_renames_the_discriminator_rule_and_keeps_its_option(
    tmp_path: Path,
) -> None:
    policy = (
        "version: 5\nproject: {{root_packages: [app]}}\n"
        "style: {{discriminator_name: type}}\n"
        "rules: {{{rule}: on}}\n"
        "ignore:\n- rule: {rule}\n  paths: [app/legacy.py]\n"
        "  reason: The partner schema names the field.\n"
    )
    write_project(
        tmp_path,
        {
            "smelt.yml": policy.format(rule="pydantic/discriminator-name-convention"),
            "app/__init__.py": "",
            "app/legacy.py": "",
        },
    )
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert path.read_text(encoding="utf-8") == policy.format(
        rule="modeling/discriminator-name-convention"
    )


def test_migrate_renames_rules_in_bases_members_and_aliases(tmp_path: Path) -> None:
    files = {
        "base.yml": "version: 5\nrules: {frameworks/redundant-dishka-provider: on}\n",
        "smelt.yml": (
            "extends: base.yml\n"
            + textwrap.dedent(MEMBER_BOUNDARIES["smelt.yml"]).lstrip()
            + "rules: {frameworks/prefer-secret-type: on}\n"
        ),
        "packages/core/smelt.yml": (
            "rules: &shared {frameworks/prefer-pydantic-model: on}\n"
            "overrides: {core: {match: core, rules: *shared}}\n"
        ),
    }
    write_project(tmp_path, {**MEMBER_BOUNDARIES, **files})
    add_packs(tmp_path, "dishka")
    before = {name: (tmp_path / name).read_text(encoding="utf-8") for name in files}
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    after = {name: (tmp_path / name).read_text(encoding="utf-8") for name in files}
    assert after == {
        "base.yml": before["base.yml"].replace(
            "frameworks/redundant-dishka-provider", "dishka/redundant-provider"
        ),
        "smelt.yml": before["smelt.yml"].replace(
            "frameworks/prefer-secret-type", "pydantic/prefer-secret-type"
        ),
        "packages/core/smelt.yml": before["packages/core/smelt.yml"].replace(
            "frameworks/prefer-pydantic-model", "pydantic/prefer-model"
        ),
    }
    assert main(["--config", str(path), "check"]) == 0


def test_migrate_keeps_a_policy_that_names_a_rule_twice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """version: 3
project: {root_packages: [app]}
rules:
  frameworks/prefer-secret-type: error
  pydantic/prefer-secret-type: warning
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2

    assert "pydantic/prefer-secret-type is already configured here" in (
        capsys.readouterr().err
    )
    assert path.read_text(encoding="utf-8") == source


def _review_v5(root: Path) -> int:
    return main(
        ["config", "migrate", "--config", str(root / "smelt.yml"), "--review-v5"]
    )


def test_projects_can_upgrade_a_shared_versioned_base_in_sequence(
    tmp_path: Path,
) -> None:
    config = "extends: ../base.yml\nproject: {root_packages: [app]}\n"
    root = write_project(
        tmp_path,
        {
            "base.yml": "version: 4\nrules: {tests/unbounded-wait: warning}\n",
            "first/smelt.yml": config
            + "rules: {visibility/prefer-private-symbol: hint}\n",
            "first/app/__init__.py": "",
            "second/smelt.yml": config
            + "rules: {complexity/excess-module-imports: {severity: error, max: 12}}\n",
            "second/app/__init__.py": "",
        },
    )
    one = root / "first/smelt.yml"
    two = root / "second/smelt.yml"
    shared = root / "base.yml"
    assert _review_v5(one.parent) == 0
    assert _review_v5(two.parent) == 0

    assert main(["config", "migrate", "--config", str(one), "--write"]) == 0
    migrated = shared.read_bytes()
    assert b"version: 5" in migrated
    assert b"tests/unbounded-wait: on" in migrated
    assert b"visibility/prefer-private-symbol: on" in one.read_bytes()
    assert b"severity: error" in two.read_bytes()

    assert main(["config", "migrate", "--config", str(two), "--write"]) == 0
    assert b"state: on, max: 12" in two.read_bytes()
    assert shared.read_bytes() == migrated
    assert main(["check", "--config", str(one)]) == 0
    assert main(["check", "--config", str(two)]) == 0


def test_migration_uses_the_feature_policy_inherited_from_the_base(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "base.yml": "version: 3\narchitecture:\n  features: {root: app.features}\n",
            "smelt.yml": (
                "extends: base.yml\nproject: {root_packages: [app]}\n"
                "architecture:\n  layers: {api: {path: interfaces}}\n"
            ),
            "app/__init__.py": "",
            "app/features/orders/interfaces/__init__.py": "",
        },
    )
    path = root / "smelt.yml"
    assert main(["config", "migrate", "--config", str(path), "--write"]) == 0
    assert _document(path.read_text(encoding="utf-8"))["architecture"][
        "feature_paths"
    ] == {"api": "interfaces"}
    assert b"version: 5" in (root / "base.yml").read_bytes()


@pytest.mark.parametrize("flag", ["--review-v3", "--review-v5"])
def test_current_project_rejects_an_inapplicable_review_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str
) -> None:
    config = "version: 5\nproject: {root_packages: [app]}\n"
    write_project(tmp_path, {"smelt.yml": config, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    assert main(["config", "migrate", "--config", str(path), flag]) == 2
    assert f"{flag} requires version" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == config


def test_preview_follows_bases_and_counts_only_effective_findings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "base.yml": (
                "rules:\n"
                "  complexity/excess-positional-parameters: {severity: hint, max: 1}\n"
                "  modeling/anonymous-dict-return: off\n"
            ),
            "smelt.yml": (
                "version: 4\nextends: base.yml\n"
                "project: {root_packages: [app]}\n"
                "rules:\n"
                "  modeling/anonymous-dict-return: {min_keys: 2}\n"
                "  complexity/excess-positional-parameters: {max: 2}\n"
                "overrides:\n"
                "  internal:\n"
                "    match: app.internal\n"
                "    rules: {complexity/excess-positional-parameters: error}\n"
            ),
            "app/__init__.py": "",
            "app/public.py": (
                "def save(a, b, c): return {'name': a, 'value': b}\n"
                "def read(a, b): return b\n"
            ),
            "app/internal/__init__.py": "def save(a, b, c): return a\n",
        },
    )
    before = {p: p.read_bytes() for p in root.glob("*.yml")}
    assert _review_v5(root) == 1
    report = capsys.readouterr().out
    assert "1  complexity/excess-positional-parameters" in report
    assert "app/public.py" in report
    assert "app/internal/__init__.py" not in report
    assert "base.yml" in report
    assert "state: on, max: 1" in report
    assert "version: 5" in report
    assert before == {p: p.read_bytes() for p in root.glob("*.yml")}


def test_preview_resolves_catalog_defaults_and_member_decisions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 4\nproject: {workspace: uv, source_roots: [src]}\n"
                "rules: {modeling/anonymous-dict-return: on}\n"
            ),
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["libs/*"]\n',
            "libs/core/pyproject.toml": '[project]\nname = "core"\n',
            "libs/client/pyproject.toml": '[project]\nname = "client"\n',
            "libs/core/src/core/__init__.py": "def one(): return {'a': 1, 'b': 2, 'c': 3}\n",
            "libs/client/src/client/__init__.py": "def two(): return {'a': 1, 'b': 2, 'c': 3}\n",
            "libs/client/smelt.yml": (
                "rules: {modeling/anonymous-dict-return: {severity: off, reason: External format.}}\n"
            ),
        },
    )
    assert _review_v5(root) == 1
    report = capsys.readouterr().out
    assert "1  modeling/anonymous-dict-return" in report
    assert "libs/core/src/core/__init__.py" in report
    assert "libs/client/src/client/__init__.py" not in report
    assert "state: off, reason: External format." in report


def test_preview_preserves_named_choices_and_drops_caps_without_enabling_families(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nproject: {root_packages: [app]}\n"
                "rules:\n  complexity: warning\n"
                "  complexity/excess-positional-parameters: error  # keep\n"
                "  tests: off\n"
            ),
            "app/__init__.py": "",
        },
    )
    assert _review_v5(root) == 0
    report = capsys.readouterr().out
    assert "+ complexity/excess-positional-parameters: on # keep" in " ".join(
        report.split()
    )
    assert "+  complexity: on" not in report
    assert "-  complexity: warning" in report


@pytest.mark.parametrize(
    ("rules", "message"),
    [
        ("ALL: off, complexity: warning", "ALL: off"),
        ("complexity/does-not-exist: warning", "complexity/does-not-exist"),
        ("complexity: {severity: hint, reason: Legacy.}", "reason"),
    ],
)
def test_unsafe_binding_migration_leaves_the_entire_chain_intact(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], rules: str, message: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "base.yml": "version: 4\nrules: {tests/unbounded-wait: hint}\n",
            "smelt.yml": (
                "extends: base.yml\nproject: {root_packages: [app]}\n"
                f"rules: {{{rules}, complexity/excess-positional-parameters: error}}\n"
            ),
            "app/__init__.py": "",
        },
    )
    before = {p: p.read_bytes() for p in root.glob("*.yml")}
    assert _review_v5(root) == 2
    assert message in capsys.readouterr().err
    assert (
        main(["config", "migrate", "--config", str(root / "smelt.yml"), "--write"]) == 2
    )
    assert message in capsys.readouterr().err
    assert before == {p: p.read_bytes() for p in root.glob("*.yml")}


@pytest.mark.parametrize("cap", ["ALL: warning", "complexity: hint"])
def test_removing_a_cap_must_not_activate_a_later_parameter_only_entry(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], cap: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "base.yml": "rules: {complexity/duplicate-function: error}\n",
            "limits.yml": f"rules: {{{cap}}}\n",
            "smelt.yml": (
                "version: 4\nextends: [base.yml, limits.yml]\n"
                "project: {root_packages: [app]}\n"
                "rules: {complexity/excess-positional-parameters: {max: 1}}\n"
            ),
            "app/__init__.py": "def save(a, b): return a\n",
        },
    )
    before = {p: p.read_bytes() for p in root.glob("*.yml")}

    for mode in ("--review-v5", "--write"):
        assert (
            main(["config", "migrate", "--config", str(root / "smelt.yml"), mode]) == 2
        )
        message = capsys.readouterr().err
        assert "rules.complexity/excess-positional-parameters" in message
        assert "inherited cap" in message
        assert before == {p: p.read_bytes() for p in root.glob("*.yml")}


def test_preview_preserves_a_named_choice_under_an_intervening_cap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "base.yml": "rules: {complexity/excess-positional-parameters: error}\n",
            "limits.yml": "rules: {ALL: warning}\n",
            "smelt.yml": (
                "version: 4\nextends: [base.yml, limits.yml]\n"
                "project: {root_packages: [app]}\n"
                "rules: {complexity/excess-positional-parameters: {max: 1}}\n"
            ),
            "app/__init__.py": "def save(a, b): return a\n",
        },
    )

    assert _review_v5(root) == 1
    assert "1  complexity/excess-positional-parameters" in capsys.readouterr().out


def test_preview_gives_the_first_named_limit_priority_over_a_local_cap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 4\nproject: {root_packages: [app], test_roots: [tests]}\n"
                "rules: {ALL: warning, tests/excess-patches: {max: 0}}\n"
            ),
            "app/__init__.py": "",
            "tests/test_task.py": "def test_save(mocker): mocker.patch('app.save')\n",
        },
    )

    assert _review_v5(root) == 0
    assert "0 findings would start failing" in capsys.readouterr().out
    assert (
        main(["config", "migrate", "--config", str(root / "smelt.yml"), "--write"]) == 0
    )
    assert main(["check", "--config", str(root / "smelt.yml")]) == 1
    assert "tests/excess-patches" in capsys.readouterr().out


def test_preview_converts_inherited_paths_and_optional_imports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 3\nextends: base.yml\nproject: {root_packages: [app]}\n"
                "architecture:\n  optional_import_entries: [app]\n"
            ),
            "base.yml": (
                "architecture:\n  layers:\n    api: {path: api}\n"
                "  optional_imports:\n    web: {entries: [app.api], imports: [fastapi]}\n"
            ),
            "app/__init__.py": "",
            "app/api.py": "import fastapi\n",
        },
    )
    assert _review_v5(root) in (0, 1)
    report = capsys.readouterr().out
    assert "root_paths:" in report
    assert "api: api" in report
    assert "add_entries: [app.api]" in report
    assert "default_entries: [app]" in report


def test_preview_reports_configuration_diagnostics_and_list_overrides(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": (
                "version: 4\nproject: {root_packages: [app]}\n"
                "architecture:\n  importers:\n    nonexistentdependency: {only: [app]}\n"
                "overrides:\n  - match: app\n    rules:\n"
                "      complexity/excess-positional-parameters: {severity: warning, max: 1}\n"
            ),
            "app/__init__.py": "def save(a, b): return a\n",
        },
    )
    assert _review_v5(root) == 1
    report = capsys.readouterr().out
    assert "1  architecture.importers.nonexistentdependency" in report
    assert "state: on, max: 1" in report
    assert "2 findings would start failing" in report
