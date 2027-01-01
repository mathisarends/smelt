from __future__ import annotations

import json
import textwrap
from typing import TYPE_CHECKING, Any

import pytest

from smelt import __version__
from smelt.cli import main
from smelt.config import load_config
from smelt.config.schema import schema_url
from smelt.config.strict_yaml import load_yaml
from tests.helpers import MEMBER_BOUNDARIES, write_project

if TYPE_CHECKING:
    from pathlib import Path


def _document(text: str) -> dict[str, Any]:
    document = load_yaml(text)
    assert isinstance(document, dict)
    return document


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
    assert _document(after)["architecture"] == {"third_party": {"api": ["httpx"]}}
    assert "# import direction" in (tmp_path / "base.yml").read_text(encoding="utf-8")
    arch = load_config(path).config.architecture
    api = arch.layers["api"]
    assert api.may_depend_on == ("domain",)
    assert api.modules == ("app.web",)
    assert api.path == "presentation"
    assert arch.libraries_of("api") == ("httpx",)
    assert arch.libraries_of("domain") == ()
    assert main([*args, "--write"]) == 0
    assert path.read_text(encoding="utf-8") == after


def test_migrate_splits_call_arguments(tmp_path: Path) -> None:
    path = tmp_path / "smelt.yml"
    config = """\
version: 5
project: {root_packages: [app]}
rules: {complexity/inline-call-argument: on}
ignore:
  - rule: complexity/inline-call-argument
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


def test_migrate_updates_the_editor_schema_with_the_version(tmp_path: Path) -> None:
    modeline = "# yaml-language-server: $schema={}\n"
    policy = "version: 5\nproject: {root_packages: [app]}\n"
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

    assert (
        path.read_text(encoding="utf-8")
        == policy.replace("version: 5", "version: 6") + "rules: {}\n"
    )


def test_migrate_keeps_blank_lines_of_a_crlf_file(tmp_path: Path) -> None:
    source = "version: 5\n\nproject:\n  root_packages: [app]\n\nrules:\n  frameworks/prefer-pydantic-model: on\n"
    write_project(tmp_path, {"app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    path.write_bytes(source.replace("\n", "\r\n").encode())

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    expected = source.replace("version: 5", "version: 6").replace(
        "frameworks/prefer-pydantic-model", "pydantic/prefer-model"
    )
    assert path.read_bytes() == expected.replace("\n", "\r\n").encode()


def test_v5_preview_and_write_drop_retired_rules_and_ignores(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """\
version: 5
project: {root_packages: [app]}
rules:
  layout/missing-interface-docstring: on
  typing/prefer-self-return: on
ignore:
  - {rule: layout/missing-interface-docstring, paths: [app/api.py], reason: Generated.}
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    args = ["config", "migrate", "--config", str(path)]
    assert main(args) == 0
    preview = capsys.readouterr().out
    assert "Removed rules.layout/missing-interface-docstring" in preview
    assert "only repeats the signature" in preview
    assert path.read_text(encoding="utf-8") == source
    assert main([*args, "--write"]) == 0
    migrated = _document(path.read_text(encoding="utf-8"))
    assert migrated["rules"] == {"typing/prefer-self-return": "on"}
    assert migrated["ignore"] == []


def test_migrate_renames_document_budgets_in_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """\
version: 5
extends: base.yml
project: {root_packages: [app]}
docs:
  budgets:
    "docs/*.md": 250  # Keep guides short.
  markdown: [README.md, "docs/*.md"]
"""
    base = "docs: {budgets: {README.md: 400}}\n"
    write_project(
        tmp_path, {"smelt.yml": source, "base.yml": base, "app/__init__.py": ""}
    )
    path = tmp_path / "smelt.yml"
    inherited = tmp_path / "base.yml"
    args = ["config", "migrate", "--config", str(path)]

    assert main(args) == 0
    assert "Renamed docs.budgets to docs.prose_budgets" in capsys.readouterr().out
    assert path.read_text(encoding="utf-8") == source
    assert inherited.read_text(encoding="utf-8") == base

    assert main([*args, "--write"]) == 0
    assert load_config(path).config.docs.prose_budgets == {
        "README.md": 400,
        "docs/*.md": 250,
    }
    assert main([*args, "--write"]) == 0
    assert path.read_text(encoding="utf-8") == source.replace(
        "version: 5", "version: 6"
    ).replace("budgets:", "prose_budgets:")
    assert inherited.read_text(encoding="utf-8") == base.replace(
        "version: 5", "version: 6"
    ).replace("budgets:", "prose_budgets:")


def test_migrate_refuses_to_overwrite_prose_budgets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """\
version: 5
project: {root_packages: [app]}
docs:
  budgets: {README.md: 400}
  prose_budgets: {README.md: 200}
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"

    assert main(["config", "migrate", "--config", str(path), "--write"]) == 2
    assert "prose_budgets already exists" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == source


def test_migrate_clears_the_last_pack_without_deleting_its_snapshot(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nextensions: [package:smelt-cli/fastapi]\n",
            "app/__init__.py": "",
            ".smelt/extensions/fastapi.json": "{}",
        },
    )
    path = tmp_path / "smelt.yml"
    assert main(["config", "migrate", "--config", str(path), "--write"]) == 0
    assert _document(path.read_text(encoding="utf-8"))["extensions"] == []
    assert (tmp_path / ".smelt/extensions/fastapi.json").read_text(
        encoding="utf-8"
    ) == "{}"


@pytest.mark.parametrize("version", [5, 6])
def test_migrate_keeps_the_dishka_check_when_its_pack_becomes_built_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], version: int
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": f"""
                version: {version}
                extends: [.smelt/base.yml]
                project: {{root_packages: [app]}}
                extensions: [package:smelt-cli/dishka]
            """,
            ".smelt/base.yml": "rules: {dishka/redundant-provider: on}\n",
            ".smelt/extensions/dishka.json": '{"format": 1, "namespace": "dishka", "rules": []}',
            "app/__init__.py": """
                from dishka import Provider, provide
                class Query:
                    def __init__(self, db: Database): ...
                class Queries(Provider):
                    @provide
                    def query(self, db: Database) -> Query:
                        return Query(db)
            """,
        },
    )
    path = tmp_path / "smelt.yml"
    config = ["--config", str(path)]
    assert main([*config, "check"]) == 2
    assert "the dishka rules are built in" in capsys.readouterr().err

    assert main([*config, "config", "migrate", "--write"]) == 0
    assert "the Dishka rules are built in" in capsys.readouterr().out
    assert _document(path.read_text(encoding="utf-8"))["extensions"] == []

    assert main([*config, "check", "--format", "json"]) == 1
    [finding] = json.loads(capsys.readouterr().out)["violations"]
    assert (finding["rule"], finding["line"]) == ("dishka/redundant-provider", 6)


def test_migrate_removes_retired_packs_and_preserves_other_sources(
    tmp_path: Path,
) -> None:
    source = """\
version: 5
project: {root_packages: [app]}
extensions:
  - package:smelt-cli/fastapi
  - .smelt/rules.py
  - package:smelt-cli/fastapi-canon
rules:
  fastapi/missing-route-contract: on
  fastapi-canon/contract-in-router: off
  project/helper: on
ignore:
  - {rule: FWK004, modules: [app], reason: Legacy.}
"""
    write_project(
        tmp_path,
        {
            "smelt.yml": source,
            "app/__init__.py": "",
            ".smelt/rules.py": 'from smelt.rules import classes, forbid\nforbid("project/helper", classes.named("Helper"), hint="Name the task.")',
        },
    )
    path = tmp_path / "smelt.yml"
    args = ["config", "migrate", "--config", str(path)]
    assert main(args) == 0
    assert path.read_text(encoding="utf-8") == source
    assert main([*args, "--write"]) == 0
    migrated = _document(path.read_text(encoding="utf-8"))
    assert migrated["extensions"] == [".smelt/rules.py"]
    assert migrated["rules"] == {"project/helper": "on"}
    assert migrated["ignore"] == []


def test_migration_removes_only_the_two_retired_duplication_checks(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = """\
version: 5
project: {root_packages: [app]}
rules:
  complexity/duplicate-function: on
  complexity/duplicate-parameter-group: on
  complexity/repeated-numeric-factor: off
ignore:
  - {rule: complexity/repeated-numeric-factor, paths: [app/api.py], reason: Units.}
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"
    args = ["config", "migrate", "--config", str(path)]
    assert main(args) == 0
    preview = capsys.readouterr().out
    assert "matching parameter names" in preview
    assert "unrelated units" in preview
    assert path.read_text(encoding="utf-8") == source
    assert main([*args, "--write"]) == 0
    migrated = _document(path.read_text(encoding="utf-8"))
    assert migrated["rules"] == {"complexity/duplicate-function": "on"}
    assert migrated["ignore"] == []


def test_migrate_drops_a_removed_rule_that_set_a_limit(tmp_path: Path) -> None:
    kept = "version: 5\nproject: {root_packages: [app]}\nrules:\n  docs/missing-document-budget: on\n"
    removed = "  docs/excess-paragraph-words: {max: 75}\n"
    write_project(tmp_path, {"smelt.yml": kept + removed, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    assert path.read_text(encoding="utf-8") == kept.replace("version: 5", "version: 6")


def test_refused_v5_migration_never_reports_success_or_a_diff(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """\
version: 5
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
                {"match": "app.core", "rules": {"api/reexport-convention": "off"}},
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
        "version: 6\nproject: {root_packages: [app]}\n"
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
    ).replace("version: 5", "version: 6")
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

    result = _document(path.read_text(encoding="utf-8"))
    assert result["version"] == 6
    assert "style" not in result
    assert result["rules"] == {
        "modeling/discriminator-name-convention": {"name": "type"}
    }
    assert result["ignore"] == [
        {
            "rule": "modeling/discriminator-name-convention",
            "paths": ["app/legacy.py"],
            "reason": "The partner schema names the field.",
        }
    ]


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
    before = {name: (tmp_path / name).read_text(encoding="utf-8") for name in files}
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 0

    after = {name: (tmp_path / name).read_text(encoding="utf-8") for name in files}
    assert after == {
        "base.yml": before["base.yml"]
        .replace("version: 5", "version: 6")
        .replace("frameworks/redundant-dishka-provider", "dishka/redundant-provider"),
        "smelt.yml": before["smelt.yml"]
        .replace("version: 5", "version: 6")
        .replace("frameworks/prefer-secret-type", "pydantic/prefer-secret-type"),
        "packages/core/smelt.yml": before["packages/core/smelt.yml"].replace(
            "frameworks/prefer-pydantic-model", "pydantic/prefer-model"
        ),
    }
    assert main(["--config", str(path), "check"]) == 0


def test_migrate_keeps_a_policy_that_names_a_rule_twice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """version: 5
project: {root_packages: [app]}
rules:
  frameworks/prefer-secret-type: on
  pydantic/prefer-secret-type: off
"""
    write_project(tmp_path, {"smelt.yml": source, "app/__init__.py": ""})
    path = tmp_path / "smelt.yml"

    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2

    assert "pydantic/prefer-secret-type is already configured here" in (
        capsys.readouterr().err
    )
    assert path.read_text(encoding="utf-8") == source


@pytest.mark.parametrize("version", [1, 2, 3, 4])
def test_old_versions_require_the_last_converter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], version: int
) -> None:
    path = tmp_path / "smelt.yml"
    original = f"version: {version}\nproject: {{root_packages: [app]}}\n"
    path.write_text(original, encoding="utf-8")
    assert main(["--config", str(path), "config", "migrate", "--write"]) == 2
    assert "0.40.0" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == original


def test_migration_requires_explicit_baseline_removal_before_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = "rules: {meta/resolved-debt: on}\n"
    project = "version: 5\nextends: base.yml\nproject: {root_packages: [app]}\n"
    configured = project + "debt: accepted.json\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": configured,
            "base.yml": base,
            "app/__init__.py": "",
            "accepted.json": "retained for review",
        },
    )
    path = tmp_path / "smelt.yml"
    args = ["config", "migrate", "--config", str(path), "--write"]
    assert main(args) == 2
    assert "debt was removed" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == configured
    assert (tmp_path / "base.yml").read_text(encoding="utf-8") == base
    path.write_text(project, encoding="utf-8")
    assert main(args) == 0
    assert _document((tmp_path / "base.yml").read_text(encoding="utf-8")) == {
        "rules": {}
    }
    assert (tmp_path / "accepted.json").read_text(
        encoding="utf-8"
    ) == "retained for review"


def _layer_changes(
    root: Path, capsys: pytest.CaptureFixture[str], architecture: str
) -> list[str]:
    config = "version: 5\nproject: {root_packages: [app]}\n"
    path = root / "smelt.yml"
    path.write_text(config + textwrap.dedent(architecture), encoding="utf-8")
    assert main(["--config", str(path), "config", "migrate"]) == 0
    lines = capsys.readouterr().out.splitlines()
    return [line for line in lines if line.startswith("Layer changes")]


def test_migrate_names_modules_that_change_their_layer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/events.py": "",
            "app/domain.py": "",
            "app/features/__init__.py": "",
            "app/features/chat/__init__.py": "",
            "app/features/chat/events.py": "",
            "app/features/chat/domain.py": "",
        },
    )

    changes = _layer_changes(
        tmp_path,
        capsys,
        """\
        architecture:
          features: {root: app.features}
          layers:
            domain: {feature_path: domain}
            features: {modules: [app.features]}
            events: {modules: [app.events]}
        """,
    )

    assert changes == ["Layer changes from none to domain: app.domain."]


@pytest.mark.parametrize(
    "layers",
    [
        pytest.param(
            "{layer_root: app, layers: {base: {}, web: {may_depend_on: [base]}}}",
            id="layer-root",
        ),
        pytest.param(
            "{layers: {base: {root_path: base}, web: {modules: [app.web]}}}",
            id="paths-and-modules",
        ),
        pytest.param(
            "{layer_root: app, layers: {base: [], web: [base]}}", id="already-migrated"
        ),
    ],
)
def test_migrate_reports_no_layer_change_when_each_module_keeps_its_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], layers: str
) -> None:
    write_project(
        tmp_path,
        {"app/__init__.py": "", "app/base/__init__.py": "", "app/web/views.py": ""},
    )

    assert _layer_changes(tmp_path, capsys, f"architecture: {layers}\n") == []


def test_migrate_names_layer_changes_of_a_workspace_member(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(
        tmp_path,
        {
            "pyproject.toml": '[tool.uv.workspace]\nmembers = ["api"]\n',
            "smelt.yml": "version: 5\nproject: {workspace: uv}\n",
            "api/pyproject.toml": '[project]\nname = "api"\nversion = "1"\n',
            "api/smelt.yml": (
                "architecture:\n"
                "  features: {root: api.features}\n"
                "  layers: {domain: {feature_path: domain}}\n"
            ),
            "api/src/api/__init__.py": "",
            "api/src/api/domain.py": "",
            "api/src/api/features/__init__.py": "",
            "api/src/api/features/chat/__init__.py": "",
            "api/src/api/features/chat/domain.py": "",
        },
    )

    assert main(["--config", str(tmp_path / "smelt.yml"), "config", "migrate"]) == 0
    assert "Layer changes from none to domain: api.domain." in capsys.readouterr().out
