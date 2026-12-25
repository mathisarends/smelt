from __future__ import annotations

import yaml

from smelt.engine.migration import (
    RuleEnablement,
    binding_policy,
    enable_rules,
    migrate_policy,
)


def test_binding_policy_keeps_unrelated_spacing_and_quotes() -> None:
    untouched = (
        "project: {root_packages: [app,  plugins]}  # warning\n"
        "style:\n  forbidden_names: [error, warning, hint, severity]\n"
    )
    text = (
        "version: 4  # workspace\n"
        f"{untouched}"
        "rules: {a: 'hint', b: error, c: {max: 4}, d: off}\n"
        "overrides:\n  - match: app\n"
        '    rules: {a: {"severity": "warning", reason: "a warning"}}\n'
    )

    migrated = binding_policy(text)

    assert migrated.text == (
        "version: 5  # workspace\n"
        f"{untouched}"
        "rules: {a: 'on', b: on, c: {max: 4}, d: off}\n"
        "overrides:\n  - match: app\n"
        '    rules: {a: {"state": "on", reason: "a warning"}}\n'
    )


def test_binding_policy_updates_a_shared_anchor_once() -> None:
    text = "rules: {a: &base {severity: off, reason: Legacy.}, b: *base}\n"

    assert binding_policy(text).text == text.replace("severity", "state")


def test_binding_policy_keeps_scalar_aliases_for_the_same_setting() -> None:
    text = "rules: {a: &level 'hint', b: *level}\n"

    assert binding_policy(text).text == "rules: {a: &level 'on', b: *level}\n"


def test_binding_policy_keeps_a_reason_aliasing_a_converted_setting() -> None:
    text = "rules: {a: &level warning, b: {severity: off, reason: *level}}\n"

    migrated = binding_policy(text)

    assert yaml.safe_load(migrated.text)["rules"]["b"]["reason"] == "warning"


def test_strict_coverage_becomes_the_guard_rule() -> None:
    migrated = migrate_policy(
        "version: 1\nproject:\n  root_packages: [app]\n  coverage: strict\n"
    )

    data = yaml.safe_load(migrated.text)
    assert data["project"] == {"root_packages": ["app"]}
    assert data["rules"] == {"architecture/uncovered-source": "error"}


def test_configured_coverage_is_dropped_with_an_empty_project() -> None:
    migrated = migrate_policy("version: 1\nproject:\n  coverage: configured\n")

    assert yaml.safe_load(migrated.text) == {"version": 3}
    assert migrated.notes == (
        "Removed project.coverage; configured coverage is the default.",
        "Updated version 1 to version 3.",
    )


def test_strict_coverage_keeps_an_existing_guard_setting() -> None:
    migrated = migrate_policy(
        "version: 1\nproject: {coverage: strict}\nrules: {architecture/uncovered-source: error}\n"
    )

    assert yaml.safe_load(migrated.text)["rules"] == {
        "architecture/uncovered-source": "error"
    }


def test_enable_rules_adds_missing_entries_and_keeps_comments() -> None:
    text = (
        "version: 5  # policy\nrules:\n  architecture/forbidden-layer-dependency: off\n"
    )

    migrated = enable_rules(
        text,
        [
            RuleEnablement(("rules",), "architecture/forbidden-layer-dependency"),
            RuleEnablement(
                ("overrides", "api", "rules"),
                "complexity/excess-positional-parameters",
            ),
        ],
    )

    assert "# policy" in migrated.text
    data = yaml.safe_load(migrated.text)
    assert data["rules"] == {"architecture/forbidden-layer-dependency": False}
    assert data["overrides"]["api"]["rules"] == {
        "complexity/excess-positional-parameters": True
    }
    assert migrated.notes == (
        "Enabled complexity/excess-positional-parameters in overrides.api.rules; its policy enabled it implicitly before.",
    )


def test_enable_rules_without_entries_keeps_the_text() -> None:
    text = "version: 5\n"

    assert enable_rules(text, []).text == text


def test_enable_rules_appends_before_the_blank_line_closing_the_map() -> None:
    text = "rules:\n  architecture/import-cycle: on\n\nproject: {}\n"

    migrated = enable_rules(
        text,
        [RuleEnablement(("rules",), "architecture/forbidden-layer-dependency")],
    )

    assert (
        migrated.text
        == "rules:\n  architecture/import-cycle: on\n  architecture/forbidden-layer-dependency: on\n\nproject: {}\n"
    )


def test_enable_rules_keeps_the_inline_comment_of_the_last_entry() -> None:
    text = "rules:\n  architecture/import-cycle: on  # keep\n\nproject: {}\n"

    migrated = enable_rules(
        text,
        [RuleEnablement(("rules",), "architecture/forbidden-layer-dependency")],
    )

    assert migrated.text == (
        "rules:\n  architecture/import-cycle: on  # keep\n  architecture/forbidden-layer-dependency: on\n\nproject: {}\n"
    )


def test_limits_become_the_max_of_their_rule_entry_in_the_same_scope() -> None:
    migrated = migrate_policy(
        """\
version: 1
style:
  max_positional_parameters: 3
  overrides:
    api:
      match: app.api
      max_positional_parameters: {value: 2, reason: Handlers take named input.}
    jobs:
      match: app.jobs
      max_comprehension_loops: 2
tests:
  max_patches_per_test: 0
rules:
  complexity/excess-positional-parameters: error
"""
    )

    data = yaml.safe_load(migrated.text)
    assert data["version"] == 3
    assert "style" not in data or "max_positional_parameters" not in data["style"]
    assert "tests" not in data
    assert data["rules"] == {
        "complexity/excess-positional-parameters": {"severity": "error", "max": 3},
        "tests/excess-patches": {"severity": "error", "max": 0},
    }
    overrides = data["overrides"]
    assert overrides["api"]["rules"] == {
        "complexity/excess-positional-parameters": {
            "max": 2,
            "reason": "Handlers take named input.",
        }
    }
    assert overrides["jobs"]["rules"] == {
        "complexity/excess-comprehension-steps": {"severity": "hint", "max": 2}
    }
    assert migrated.notes == (
        "Moved style.max_positional_parameters to "
        "rules.complexity/excess-positional-parameters.max.",
        "Moved tests.max_patches_per_test to rules.tests/excess-patches.max.",
        "Moved style.overrides.api.max_positional_parameters to "
        "style.overrides.api.rules.complexity/excess-positional-parameters.max.",
        "Moved style.overrides.jobs.max_comprehension_loops to "
        "style.overrides.jobs.rules.complexity/excess-comprehension-steps.max.",
        "Updated version 1 to version 3.",
    )


def test_pre_family_codes_become_rule_names() -> None:
    migrated = migrate_policy(
        "version: 2\nrules: {SMT345: error}\nignore:\n  - {rule: SMT101, paths: [a.py]}\n"
    )

    data = yaml.safe_load(migrated.text)
    assert data["rules"] == {"complexity/excess-positional-parameters": "error"}
    assert data["ignore"] == [
        {"rule": "architecture/forbidden-layer-dependency", "paths": ["a.py"]}
    ]


_PROJECT = 'version: 2\nproject: {root_packages: [app], source_roots: ["."]}\n'


def test_a_block_merge_key_keeps_its_anchor_when_settings_move_under_style() -> None:
    migrated = migrate_policy(
        _PROJECT
        + """\
style:
  overrides:
    base: &base
      match: app
      private_modules: forbid  # keep
      imports: absolute
      rules: {complexity/excess-comprehension-loops: error}
    api:
      <<: *base
      match: app.api
"""
    )

    assert "  api:\n    <<: *base\n    match: app.api\n" in migrated.text
    assert "private_modules: forbid  # keep" in migrated.text
    overrides = yaml.safe_load(migrated.text)["overrides"]
    assert overrides["api"] == {
        "match": "app.api",
        "rules": {"complexity/excess-comprehension-steps": "error"},
        "style": {"private_modules": "forbid", "imports": "absolute"},
    }


def test_a_local_key_of_a_flow_merge_inherits_the_other_style_settings() -> None:
    migrated = migrate_policy(
        _PROJECT
        + """\
style:
  overrides:
    base: &base
      match: app
      private_modules: forbid
      imports: absolute
    api: {<<: *base, match: app.api, private_modules: allow}
"""
    )

    assert "style: &base_style" in migrated.text
    assert (
        "api: {<<: *base, match: app.api, style: {<<: *base_style, private_modules: allow}}"
        in migrated.text
    )
    assert yaml.safe_load(migrated.text)["overrides"]["api"] == {
        "match": "app.api",
        "style": {"private_modules": "allow", "imports": "absolute"},
    }


def test_a_merge_key_inside_rules_follows_the_renamed_rules() -> None:
    migrated = migrate_policy(
        _PROJECT
        + """\
style:
  overrides:
    base:
      match: app
      rules: &rules {complexity/excess-comprehension-loops: error, IMP004: warning}
    api:
      match: app.api
      rules: {<<: *rules, complexity/excess-comprehension-loops: hint}
"""
    )

    assert (
        "rules: {<<: *rules, complexity/excess-comprehension-steps: hint}"
        in migrated.text
    )
    assert yaml.safe_load(migrated.text)["overrides"]["api"]["rules"] == {
        "complexity/excess-comprehension-steps": "hint",
        "api/prefer-facade-import": "warning",
    }


def test_a_merge_list_keeps_its_position_and_sources() -> None:
    migrated = migrate_policy(
        _PROJECT
        + """\
style:
  overrides:
    a: &a {match: app, private_modules: forbid}
    b: &b {match: app.b, imports: absolute}
    c:
      match: app.c
      <<: [*a, *b]
"""
    )

    assert "    match: app.c\n    <<: [*a, *b]\n" in migrated.text
    assert yaml.safe_load(migrated.text)["overrides"]["c"] == {
        "match": "app.c",
        "style": {"private_modules": "forbid", "imports": "absolute"},
    }


def test_an_entry_is_written_out_when_its_source_moves_elsewhere() -> None:
    migrated = migrate_policy(
        """\
version: 1
project: {root_packages: [app]}
structure:
  contracts:
    base: &base
      match: app
      public: []
    api:
      <<: *base
      match: app.api
      imports: absolute
"""
    )

    assert "<<" not in migrated.text
    data = yaml.safe_load(migrated.text)
    assert data["architecture"]["packages"]["api"] == {
        "match": "app.api",
        "public": [],
    }
    assert data["overrides"] == {
        "api": {"match": "app.api", "style": {"imports": "absolute"}}
    }
    assert (
        "Wrote out overrides.api without <<: its anchored source changed shape in version 3."
        in migrated.notes
    )


def test_a_current_file_with_merge_keys_stays_unchanged() -> None:
    text = """\
version: 3
overrides:
  base: &base {match: app, style: {private_modules: forbid}}
  api: {<<: *base, match: app.api}
"""

    assert migrate_policy(text).text == text
