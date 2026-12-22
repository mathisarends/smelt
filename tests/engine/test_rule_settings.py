from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from smelt.analysis.files import FileIndex
from smelt.config import ConfigError, load_config, parse_config
from smelt.config.errors import UPGRADE_GUIDE_URL
from smelt.diagnostics.debt import Debt
from smelt.diagnostics.violation import Severity
from smelt.engine.briefing import build_briefing
from smelt.engine.check import CheckOptions, snippet_reader
from smelt.engine.rule_settings import (
    RuleSettings,
    RuleStatus,
    RuleUsage,
    catalog_status,
    rule_usage,
    unknown_selectors,
)
from smelt.engine.targets import resolve_target
from smelt.rules.registry import build_rule_set
from tests.helpers import (
    MEMBER_BOUNDARIES,
    check,
    violations,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_repository_policy_reviews_every_opt_in_rule(
    pytestconfig: pytest.Config,
) -> None:
    policy = load_config(pytestconfig.rootpath / "smelt.yml")
    settings = RuleSettings(build_rule_set(lazy=True), policy)

    assert settings.unconfigured_codes() == {
        "architecture/cross-feature-import",
        "architecture/member-boundary",
        "architecture/undeclared-member-dependency",
        "architecture/eager-optional-import",
        "dishka/redundant-provider",
        "fastapi-canon/contract-in-router",
        "fastapi-canon/prefer-empty-response",
        "fastapi-canon/redundant-channel-name",
        "fastapi-canon/redundant-server-name",
        "fastapi/missing-route-contract",
        "fastapi/redundant-router-name",
        "layout/module-logger-name-convention",
        "layout/workspace-layout-convention",
        "meta/unused-allowance",
        "modeling/prefer-str-enum-alias",
        "pydantic/prefer-settings",
        "typing/prefer-named-mapping-key",
    }


def test_repository_policy_covers_the_integrations_smelt_uses(
    pytestconfig: pytest.Config,
) -> None:
    policy = load_config(pytestconfig.rootpath / "smelt.yml")
    rules = build_rule_set(lazy=True)
    undecided = RuleSettings(rules, policy).unconfigured_codes()
    files = FileIndex.discover(
        policy.root, policy.config, store=policy.source, include_imports=True
    )
    used = {
        rule.code
        for rule in rules.rules
        if rule.integration is not None
        and rule.import_roots & files.import_roots[getattr(rule, "scope", "source")]
    }
    configured = {
        rule.code
        for rule in rules.rules
        if rule.integration is not None and rule.code not in undecided
    }

    assert configured == used


@pytest.mark.parametrize("value", ["off", "warning", "hint", "on"])
def test_member_weakening_requires_a_reason(tmp_path: Path, value: str) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"]
            + "rules: {complexity/excess-positional-parameters: error}\n",
            "services/api/smelt.yml": f"rules: {{complexity/excess-positional-parameters: {value}}}\n",
        },
    )

    with pytest.raises(ConfigError, match=r"requires.*reason") as caught:
        check(root)

    assert caught.value.issues[0].source is not None
    assert caught.value.issues[0].source.endswith("services/api/smelt.yml")


def test_member_weakening_names_the_yaml_selector_once(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"]
            + "rules: {modeling/str-enum-value-convention: error, modeling/dataclass-field-mutation: warning}\n",
            "services/api/smelt.yml": "rules: {modeling: off}\n",
        },
    )

    with pytest.raises(ConfigError) as caught:
        check(root)

    [issue] = caught.value.issues
    assert issue.path == "rules.modeling"
    assert issue.source == "services/api/smelt.yml"
    assert str(caught.value).splitlines() == [
        "invalid configuration in services/api/smelt.yml",
        "  rules.modeling: lowering family modeling (2 rules) below the inherited root severity requires {severity: off, reason: '...'}",
    ]


@pytest.mark.parametrize(
    "policy",
    [
        "rules: {complexity: {severity: off, reason: Legacy API migration.}}\n",
        "overrides:\n  api: {match: api, rules: {complexity/excess-positional-parameters: {severity: warning, reason: Legacy API migration.}}}\n",
    ],
)
def test_reasoned_member_and_contract_exceptions_are_accepted(
    tmp_path: Path, policy: str
) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"]
            + "rules: {complexity/excess-positional-parameters: error}\n",
            "services/api/smelt.yml": policy,
        },
    )

    assert check(root).report.violations == []


def test_specific_member_entry_cannot_borrow_a_broader_reason(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"]
            + "rules: {complexity/excess-positional-parameters: error}\n",
            "services/api/smelt.yml": "rules:\n  complexity: {severity: off, reason: Legacy API migration.}\n  complexity/excess-positional-parameters: warning\n",
        },
    )

    with pytest.raises(
        ConfigError, match=r"complexity/excess-positional-parameters.*reason"
    ):
        check(root)


def test_an_inherited_root_rule_is_included_in_the_member_guard(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "smelt.yml": MEMBER_BOUNDARIES["smelt.yml"] + "extends: policy.yml\n",
            "policy.yml": "rules: {complexity/excess-positional-parameters: {severity: warning, max: 2}}\n",
            "services/api/smelt.yml": "rules: {complexity/excess-positional-parameters: off}\n",
        },
    )

    with pytest.raises(
        ConfigError, match=r"complexity/excess-positional-parameters.*reason"
    ):
        check(root)


def test_a_member_cannot_enable_the_workspace_coverage_guard(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "services/api/smelt.yml": "rules: {architecture/uncovered-source: error}\n",
        },
    )

    with pytest.raises(ConfigError, match="covers the whole workspace"):
        check(root)


@pytest.mark.parametrize("reason", ["''", "'  '"])
def test_blank_member_override_reasons_are_invalid(tmp_path: Path, reason: str) -> None:
    root = write_project(
        tmp_path,
        {
            **MEMBER_BOUNDARIES,
            "services/api/smelt.yml": f"rules: {{complexity: {{severity: off, reason: {reason}}}}}\n",
        },
    )

    with pytest.raises(ConfigError, match="reason"):
        check(root)


def _project(tmp_path: Path, policy: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n" + policy,
            "app/__init__.py": "",
            "app/api.py": "def helper(): return 1\nprint(helper())\n",
            "app/exported.py": "__all__ = ['supported']\ndef supported(): return 1\n",
            "app/legacy/__init__.py": "",
            "app/legacy/api.py": "def helper(): return 1\nprint(helper())\n",
            "app/legacy/new/__init__.py": "",
            "app/legacy/new/api.py": "def helper(): return 1\nprint(helper())\n",
        },
    )


def test_named_rule_needs_no_second_policy_and_preserves_explicit_api(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, "rules: {visibility/prefer-private-symbol: warning}\n")

    found = check(root).report.violations

    assert {v.path for v in found} == {
        "app/api.py",
        "app/legacy/api.py",
        "app/legacy/new/api.py",
    }
    assert all(
        v.rule == "visibility/prefer-private-symbol" and v.severity == Severity.WARNING
        for v in found
    )


def test_package_only_activation_and_closest_off_and_severity(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
overrides:
  legacy:
    match: app.legacy
    rules: {visibility/prefer-private-symbol: warning}
  new:
    match: app.legacy.new
    rules: {visibility/prefer-private-symbol: error}
""",
    )

    found = check(root).report.violations

    assert [(v.path, v.severity) for v in found] == [
        ("app/legacy/api.py", Severity.WARNING),
        ("app/legacy/new/api.py", Severity.ERROR),
    ]
    with (root / "smelt.yml").open("a", encoding="utf-8") as target:
        target.write(
            "  disabled:\n    match: app.legacy.new\n    rules: {visibility/prefer-private-symbol: off}\n"
        )
    with pytest.raises(
        ConfigError, match="conflicting visibility/prefer-private-symbol"
    ):
        check(root)


def test_closest_package_override_can_reenable_a_globally_disabled_rule(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """
rules: {visibility/prefer-private-symbol: off}
overrides:
  legacy:
    match: app.legacy
    rules: {visibility/prefer-private-symbol: warning}
  new:
    match: app.legacy.new
    rules: {visibility/prefer-private-symbol: off}
""",
    )

    outcome = check(root)

    assert [v.path for v in outcome.report.violations] == ["app/legacy/api.py"]
    briefing = build_briefing(
        outcome.context,
        resolve_target(outcome.context, "app/legacy/new/planned.py"),
        outcome.report,
    )
    assert briefing.to_json()["rules"]["visibility/prefer-private-symbol"] == "off"
    assert (
        check(
            root, CheckOptions(ignore=("visibility/prefer-private-symbol",))
        ).report.violations
        == []
    )


@pytest.mark.parametrize(
    "selector",
    ["visibility/prefer-private-symbol", "visibility"],
)
def test_select_accepts_the_same_canonical_name_as_yaml(
    tmp_path: Path, selector: str
) -> None:
    root = _project(tmp_path, "")

    assert len(check(root, CheckOptions(select=(selector,))).report.violations) == 3
    assert check(root).report.violations == []


@pytest.mark.parametrize(
    "settings",
    [
        "visibility/prefer-private-symbol: warning, visibility/prefer-private-symbol: error",
        "internal-pubic-member: warning",
    ],
)
@pytest.mark.parametrize("scoped", [False, True])
def test_duplicate_aliases_and_typos_are_config_errors(
    tmp_path: Path, settings: str, scoped: bool
) -> None:
    policy = (
        f"overrides:\n  api:\n    match: app\n    rules: {{{settings}}}\n"
        if scoped
        else f"rules: {{{settings}}}\n"
    )
    with pytest.raises(ConfigError, match=r"duplicate key|unknown rule"):
        check(_project(tmp_path, policy))


def test_scoped_off_does_not_report_old_debt_as_fixed(tmp_path: Path) -> None:
    root = _project(tmp_path, "rules: {visibility/prefer-private-symbol: warning}\n")
    original = check(root)
    Debt.from_violations(
        original.report.violations, snippet_reader(original.context)
    ).write(root / "debt.json")
    with (root / "smelt.yml").open("a", encoding="utf-8") as target:
        target.write(
            "debt: debt.json\noverrides:\n  legacy:\n    match: app.legacy\n    rules: {visibility/prefer-private-symbol: off}\n"
        )

    outcome = check(root)

    assert outcome.report.violations == []
    assert outcome.resolved_debt == []


@pytest.mark.parametrize(
    "key",
    ["preset", "review_test_deadlines", "require_assertions", "member_visibility"],
)
def test_removed_switches_are_rejected_instead_of_silently_ignored(key: str) -> None:
    raw: dict[str, object] = {"version": 3, "project": {"root_packages": ["app"]}}
    if key == "preset":
        raw[key] = "maintainability"
    elif key == "member_visibility":
        raw["overrides"] = {
            "api": {"match": "app", "style": {key: "private-when-internal"}}
        }
    else:
        raw["tests"] = {key: True}
    with pytest.raises(ConfigError, match=key):
        parse_config(raw)


@pytest.mark.parametrize(
    "name",
    [
        "tests/unbounded-wait",
        "meta/unused-suppression",
        "architecture/uncovered-source",
    ],
)
def test_test_file_and_project_rules_cannot_silently_become_package_overrides(
    tmp_path: Path, name: str
) -> None:
    root = _project(
        tmp_path,
        f"overrides:\n  api:\n    match: app\n    rules: {{{name}: off}}\n",
    )

    with pytest.raises(ConfigError, match="configured at project level"):
        check(root)


def test_reasoned_ignore_accepts_the_canonical_rule_name(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
rules: {visibility/prefer-private-symbol: warning}
ignore:
  - rule: visibility/prefer-private-symbol
    modules: ['app.legacy.**']
    reason: Supported legacy callbacks used outside this repository.
""",
    )

    assert [v.path for v in check(root).report.violations] == ["app/api.py"]


_VISIBILITY_CODES = {"visibility/prefer-private-symbol"}
_VISIBILITY_SOURCE = """LIMIT = 3
def helper(): return LIMIT
def testing_hook(): return 0
class Worker:
    def __init__(self):
        self.pending = 0
        self.debug = 0
    def run(self): return helper() + self.pending
"""
_VISIBILITY_TEST = """from app.api import Worker, testing_hook
def test_api():
    worker = Worker()
    assert worker.run() == 3
    assert worker.debug == 0
    assert testing_hook() == 0
"""


_INDIVIDUAL_VISIBILITY = ", ".join(
    f"{code}: warning" for code in sorted(_VISIBILITY_CODES)
)


def _visibility_project(tmp_path: Path, policy: str = _INDIVIDUAL_VISIBILITY) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject: {{root_packages: [app]}}\nrules: {{{policy}}}\n",
            "app/__init__.py": "",
            "app/api.py": _VISIBILITY_SOURCE,
            "tests/test_api.py": _VISIBILITY_TEST,
        },
    )


def test_information_hiding_includes_test_only_apis_without_duplicates(
    tmp_path: Path,
) -> None:
    root = _visibility_project(tmp_path)
    outcome = check(root)
    findings = outcome.report.violations
    assert {v.code for v in findings} == _VISIBILITY_CODES
    assert len(findings) == 5
    assert all(v.severity == Severity.WARNING for v in findings)
    assert findings == violations(root, CheckOptions())
    assert not {
        "layout/misplaced-static-helper",
        "layout/misplaced-private-constant",
    } & {rule.code for rule, _ in outcome.active}


def test_existing_individual_configuration_retains_identical_findings(
    tmp_path: Path,
) -> None:
    root = _visibility_project(tmp_path)
    grouped = violations(root, CheckOptions(select=("visibility",)))
    _visibility_project(
        tmp_path, ", ".join(f"{code}: warning" for code in sorted(_VISIBILITY_CODES))
    )
    assert violations(root) == grouped


@pytest.mark.parametrize(
    "policy",
    [
        "visibility: off, visibility/prefer-private-symbol: warning",
        "visibility/prefer-private-symbol: warning, visibility: off",
    ],
)
def test_specific_rule_overrides_group_regardless_of_key_order(
    tmp_path: Path, policy: str
) -> None:
    findings = violations(_visibility_project(tmp_path, policy))
    assert {v.code for v in findings} == {"visibility/prefer-private-symbol"}


@pytest.mark.parametrize(
    "policy",
    [
        "visibility: off, visibility/prefer-private-symbol: error",
        "visibility/prefer-private-symbol: error, visibility: off",
    ],
)
def test_group_can_be_disabled_with_one_individual_exception(
    tmp_path: Path, policy: str
) -> None:
    findings = violations(_visibility_project(tmp_path, policy))
    assert len(findings) == 5
    assert {(item.rule, item.severity) for item in findings} == {
        ("visibility/prefer-private-symbol", Severity.ERROR)
    }


def test_individual_severity_override(tmp_path: Path) -> None:
    findings = violations(
        _visibility_project(
            tmp_path,
            _INDIVIDUAL_VISIBILITY.replace(
                "visibility/prefer-private-symbol: warning",
                "visibility/prefer-private-symbol: hint",
            ),
        )
    )
    assert {v.code for v in findings} == _VISIBILITY_CODES
    assert {
        v.severity for v in findings if v.code == "visibility/prefer-private-symbol"
    } == {Severity.HINT}
    assert len(findings) == 5


def test_group_does_not_allow_duplicate_individual_aliases(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="duplicate key"):
        check(
            _visibility_project(
                tmp_path,
                "visibility: off, visibility/prefer-private-symbol: off, visibility/prefer-private-symbol: warning",
            )
        )


@pytest.mark.parametrize("selection", ["visibility", "VISIBILITY"])
def test_cli_group_selection_needs_no_yaml_activation(
    tmp_path: Path, selection: str
) -> None:
    root = _visibility_project(tmp_path, "")
    assert violations(root) == []
    assert {
        v.code for v in violations(root, CheckOptions(select=(selection,)))
    } == _VISIBILITY_CODES


def test_cli_group_selection_respects_off_and_ignore(tmp_path: Path) -> None:
    root = _visibility_project(
        tmp_path,
        _INDIVIDUAL_VISIBILITY.replace(
            "visibility/prefer-private-symbol: warning",
            "visibility/prefer-private-symbol: off",
        ),
    )
    assert {
        v.code for v in violations(root, CheckOptions(select=("visibility",)))
    } == _VISIBILITY_CODES - {"visibility/prefer-private-symbol"}
    assert violations(root, CheckOptions(ignore=("visibility",))) == []
    _visibility_project(tmp_path, "visibility: off")
    assert violations(root, CheckOptions(select=("visibility",))) == []


def test_family_in_scoped_path_ignores(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path)
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write(
            "ignore:\n  - rule: visibility\n    paths: ['app/api.py']\n    reason: Supported external API\n"
        )
    assert violations(root) == []


def test_package_group_and_closest_individual_override(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path, "visibility: off")
    write_project(
        root,
        {
            "app/legacy/__init__.py": "",
            "app/legacy/api.py": "def helper(): return 1\nprint(helper())",
            "app/legacy/new/__init__.py": "",
            "app/legacy/new/api.py": "def helper(): return 1\nprint(helper())",
        },
    )
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write(
            "overrides:\n  legacy:\n    match: app.legacy\n    rules: {visibility/prefer-private-symbol: warning}\n  new:\n    match: app.legacy.new\n    rules: {visibility/prefer-private-symbol: error}\n"
        )
    assert [(v.path, v.severity) for v in violations(root)] == [
        ("app/legacy/api.py", Severity.WARNING),
        ("app/legacy/new/api.py", Severity.ERROR),
    ]


def test_closest_group_overrides_parent_individual_setting(tmp_path: Path) -> None:
    root = _visibility_project(
        tmp_path,
        _INDIVIDUAL_VISIBILITY.replace(
            "visibility/prefer-private-symbol: warning",
            "visibility/prefer-private-symbol: error",
        ),
    )
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write(
            "overrides:\n  api:\n    match: app\n    rules: {visibility: off}\n"
        )
    assert violations(root) == []


def test_group_configuration_preserves_stable_suppressions(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path)
    write_project(
        root,
        {
            "app/api.py": _VISIBILITY_SOURCE.replace(
                "self.pending = 0",
                "self.pending = 0  # smelt: ignore[visibility/prefer-private-symbol] -- diagnostic API",
            )
        },
    )
    outcome = check(root)
    assert len(outcome.report.violations) == 4
    assert {v.code for v in outcome.report.violations} == _VISIBILITY_CODES
    assert outcome.report.suppressed == 1


def test_debt_survives_group_adoption_and_disable_is_unassessed(tmp_path: Path) -> None:
    root = _visibility_project(
        tmp_path, ", ".join(f"{code}: warning" for code in sorted(_VISIBILITY_CODES))
    )
    previous = check(root)
    Debt.from_violations(
        previous.report.violations, snippet_reader(previous.context)
    ).write(root / "debt.json")
    _visibility_project(tmp_path)
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write("debt: debt.json\n")
    adopted = check(root)
    assert adopted.report.violations == []
    assert adopted.report.in_debt == 5
    assert adopted.resolved_debt == []
    _visibility_project(tmp_path, "visibility: off")
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write("debt: debt.json\n")
    assert check(root).resolved_debt == []


def test_group_selection_cannot_bypass_strict_coverage(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path)
    outcome = check(root, CheckOptions(select=("visibility",), strict_coverage=True))
    assert "architecture/uncovered-source" in {rule.code for rule, _ in outcome.active}


def test_group_conflicts_with_an_individual_in_another_same_package_contract(
    tmp_path: Path,
) -> None:
    root = _visibility_project(tmp_path, "")
    with (root / "smelt.yml").open("a", encoding="utf-8") as config:
        config.write(
            "overrides:\n  policy:\n    match: app\n    rules: {visibility/prefer-private-symbol: warning}\n  exception:\n    match: app\n    rules: {visibility/prefer-private-symbol: off}\n"
        )
    with pytest.raises(
        ConfigError, match="conflicting visibility/prefer-private-symbol"
    ):
        check(root)


def test_group_context_reports_effective_individual_settings(tmp_path: Path) -> None:
    root = _visibility_project(
        tmp_path,
        _INDIVIDUAL_VISIBILITY.replace(
            "visibility/prefer-private-symbol: warning",
            "visibility/prefer-private-symbol: off",
        ),
    )
    outcome = check(root)
    briefing = build_briefing(
        outcome.context,
        resolve_target(outcome.context, "app/planned.py"),
        outcome.report,
    ).to_json()
    assert briefing["rules"]["visibility/prefer-private-symbol"] == "off"


def _catalog() -> dict[str, Severity]:
    return {rule.code: rule.default_severity for rule in build_rule_set().rules}


def _severities(root: Path, options: CheckOptions | None = None) -> dict[str, Severity]:
    outcome = check(root, options) if options else check(root)
    return {rule.code: severity for rule, severity in outcome.active}


@pytest.mark.parametrize("policy", ["ALL: on", "typing: warning", "visibility: hint"])
def test_broad_yaml_entry_cannot_enable_rules(tmp_path: Path, policy: str) -> None:
    root = _visibility_project(tmp_path, policy)

    with pytest.raises(ConfigError, match="cannot enable rules"):
        check(root)


def test_all_remains_available_for_cli_exploration(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path, "")

    assert _severities(root, CheckOptions(select=("ALL",))) == _catalog()


def test_family_caps_only_active_rules_in_a_base(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path, "")
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {visibility/foreign-private-access: error, visibility/redundant-private-delegate: hint}\n",
            "smelt.yml": "extends: base.yml\nversion: 3\n"
            "project: {root_packages: [app]}\nrules: {visibility: warning, visibility/prefer-private-symbol: error}\n",
        },
    )

    active = _severities(root)

    assert active["visibility/foreign-private-access"] == Severity.WARNING
    assert active["visibility/redundant-private-delegate"] == Severity.HINT
    assert active["visibility/prefer-private-symbol"] == Severity.ERROR
    assert "api/deep-reexport" not in active


@pytest.mark.parametrize(
    "child",
    [
        pytest.param("typing/redundant-future-annotations: off", id="rule"),
        pytest.param("typing: off", id="family"),
    ],
)
def test_a_child_off_cancels_a_base_rule_without_its_policy(
    tmp_path: Path, child: str
) -> None:
    root = _visibility_project(tmp_path, "")
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {typing/redundant-future-annotations: error}\n",
            "smelt.yml": "extends: base.yml\nversion: 3\n"
            f"project: {{root_packages: [app]}}\nrules: {{{child}}}\n",
        },
    )

    assert "typing/redundant-future-annotations" not in _severities(root)


def test_a_child_cap_keeps_a_base_rule_without_its_policy_invalid(
    tmp_path: Path,
) -> None:
    root = _visibility_project(tmp_path, "")
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {typing/redundant-future-annotations: error}\n",
            "smelt.yml": "extends: base.yml\nversion: 3\n"
            "project: {root_packages: [app]}\nrules: {typing: hint}\n",
        },
    )

    with pytest.raises(ConfigError, match="policy is missing"):
        check(root)


def test_broad_selection_leaves_strict_coverage_an_error(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path, "")
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n"
            "architecture: {layers: {domain: {path: domain}}}\n"
            "rules:\n"
            "  architecture/uncovered-source: error\n"
            "  architecture/forbidden-layer-dependency: error\n"
            "  architecture: warning\n"
            "  ALL: hint\n",
        },
    )

    active = _severities(root)

    assert active["architecture/uncovered-source"] == Severity.ERROR
    assert active["architecture/forbidden-layer-dependency"] == Severity.ERROR


def test_broad_package_selection_only_selects_source_rules(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "overrides:\n  legacy:\n    match: app.legacy\n"
        "    rules: {ALL: off, tests: off, visibility/prefer-private-symbol: warning}\n",
    )

    found = check(root).report.violations

    assert {v.path for v in found if v.code == "visibility/prefer-private-symbol"} == {
        "app/legacy/api.py",
        "app/legacy/new/api.py",
    }


def test_broad_override_error_names_the_style_key(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "overrides:\n  legacy:\n    match: app.legacy\n"
        "    rules: {visibility: warning}\n",
    )

    with pytest.raises(ConfigError, match="cannot enable rules") as caught:
        check(root)

    assert caught.value.issues[0].path == "overrides.legacy.rules.visibility"


def test_a_broad_child_setting_does_not_reactivate_an_off_rule(tmp_path: Path) -> None:
    root = _visibility_project(tmp_path, "")
    write_project(
        tmp_path,
        {
            "base.yml": "rules: {visibility/prefer-private-symbol: error, visibility/redundant-private-delegate: off}\n",
            "smelt.yml": "extends: base.yml\nversion: 3\n"
            "project: {root_packages: [app]}\nrules: {visibility: warning}\n",
        },
    )

    assert {v.code for v in violations(root)} == {"visibility/prefer-private-symbol"}


_WORKSPACE = {
    "pyproject.toml": '[tool.uv.workspace]\nmembers = ["services/*", "packages/*"]\n',
    "smelt.yml": "version: 3\nproject: {workspace: uv, source_roots: [src], test_roots: [tests]}\n",
    "services/api/src/api/__init__.py": "",
    "services/api/src/api/views.py": "def helper(): return 1\nprint(helper())\n",
    "services/api/src/api/legacy/__init__.py": "def helper(): return 1\nprint(helper())\n",
    "services/api/tests/test_views.py": "def test_views():\n    print(1)\n",
    "packages/core/src/core/__init__.py": "",
    "packages/core/src/core/views.py": "def helper(): return 1\nprint(helper())\n",
    "packages/core/tests/test_core.py": "def test_core():\n    print(1)\n",
    "tests/test_e2e.py": "def test_e2e():\n    print(1)\n",
}


def _members(tmp_path: Path, files: dict[str, str]) -> Path:
    return write_project(tmp_path, {**_WORKSPACE, **files})


def test_a_member_rule_setting_refines_a_broad_root_cap(tmp_path: Path) -> None:
    source = "def helper(a, b, c, d): return a + b + c + d\n"
    root = _members(
        tmp_path,
        {
            "smelt.yml": _WORKSPACE["smelt.yml"] + "rules: {complexity: hint}\n",
            "services/api/smelt.yml": "rules: {complexity/excess-positional-parameters: {severity: warning, max: 3}}\n",
            "services/api/src/api/views.py": source,
            "packages/core/src/core/views.py": source,
        },
    )

    [finding] = violations(root)
    assert (finding.code, finding.member, finding.severity) == (
        "complexity/excess-positional-parameters",
        "services/api",
        Severity.WARNING,
    )


def test_member_rules_reach_its_sources_and_tests_only(tmp_path: Path) -> None:
    root = _members(
        tmp_path,
        {
            "services/api/smelt.yml": "rules:\n"
            "  visibility/prefer-private-symbol: warning\n"
            "  tests/missing-outcome-check: hint\n"
        },
    )

    found = {(v.rule, v.path, v.severity) for v in check(root).report.violations}

    assert found == {
        (
            "visibility/prefer-private-symbol",
            "services/api/src/api/legacy/__init__.py",
            Severity.WARNING,
        ),
        (
            "visibility/prefer-private-symbol",
            "services/api/src/api/views.py",
            Severity.WARNING,
        ),
        (
            "tests/missing-outcome-check",
            "services/api/tests/test_views.py",
            Severity.HINT,
        ),
    }


def test_a_package_contract_beats_the_member_setting(tmp_path: Path) -> None:
    root = _members(
        tmp_path,
        {
            "services/api/smelt.yml": "rules: {visibility/prefer-private-symbol: warning}\n"
            "overrides:\n  legacy:\n    match: api.legacy\n"
            "    rules: {visibility/prefer-private-symbol: off}\n"
        },
    )

    found = {v.path for v in check(root).report.violations}

    assert found == {"services/api/src/api/views.py"}


def test_a_member_cannot_relax_strict_coverage(tmp_path: Path) -> None:
    root = _members(
        tmp_path,
        {
            "smelt.yml": _WORKSPACE["smelt.yml"]
            + "rules: {architecture/uncovered-source: error}\n",
            "services/api/smelt.yml": "rules: {architecture/uncovered-source: warning}\n",
        },
    )

    with pytest.raises(ConfigError, match="strict coverage must remain") as caught:
        check(root)

    assert caught.value.issues[0].path == "rules.architecture/uncovered-source"


def test_rule_and_ignore_selector_mistakes_are_reported_together(
    tmp_path: Path,
) -> None:
    policy = (
        "rules: {import-cycle: error, typing/no-such-rule: hint}\n"
        "ignore:\n"
        "  - {rule: private-test-access, paths: [app/api.py], reason: legacy}\n"
        "  - {rule: yaml-file-extension, paths: [app/api.py], reason: legacy}\n"
    )

    with pytest.raises(ConfigError) as caught:
        check(_project(tmp_path, policy))

    assert [issue.path for issue in caught.value.issues] == [
        "rules.import-cycle",
        "rules.typing/no-such-rule",
        "ignore[0].rule",
        "ignore[1].rule",
    ]


def test_unknown_selectors_of_an_unvalidated_config() -> None:
    raw = {
        "rules": {"ALL": "off", "api": "hint", "import-cycle": "error"},
        "ignore": [{"rule": "architecture"}, {"rule": "private-test-access"}, "broken"],
        "structure": {},
    }

    found = unknown_selectors(raw, build_rule_set())

    assert [(issue.path, issue.message) for issue in found] == [
        (
            "rules.import-cycle",
            'unknown rule "import-cycle"; renamed to "architecture/import-cycle"; '
            f"run `smelt config migrate` (see {UPGRADE_GUIDE_URL})",
        ),
        (
            "ignore[1].rule",
            'unknown rule "private-test-access"; renamed to "tests/private-access"; '
            f"run `smelt config migrate` (see {UPGRADE_GUIDE_URL})",
        ),
    ]


@pytest.mark.parametrize(
    ("policy", "location", "message"),
    [
        (
            "rules: {complexity: {severity: hint, max: 3}}",
            "rules.complexity.max",
            "max belongs to an individual rule",
        ),
        (
            "rules: {architecture/import-cycle: {severity: error, max: 3}}",
            "rules.architecture/import-cycle.max",
            "this rule takes no max",
        ),
        (
            "rules: {complexity/excess-comprehension-steps: {severity: hint, max: 0}}",
            "rules.complexity/excess-comprehension-steps.max",
            "max must be at least 1",
        ),
        (
            "rules: {complexity/excess-positional-parameters: {min_keys: 3}}",
            "rules.complexity/excess-positional-parameters.min_keys",
            "min_keys belongs to modeling/anonymous-dict-return",
        ),
        (
            "rules: {tests/excess-patches: error}\noverrides:\n"
            "    api: {match: app, rules: {tests/excess-patches: {max: 1}}}",
            "overrides.api.rules.tests/excess-patches.max",
            "this limit applies to the whole project",
        ),
        (
            "rules: {docs/excess-paragraph-words: {max: 75}}\noverrides:\n"
            "    api: {match: app, rules: {docs/excess-paragraph-words: {max: 1}}}",
            "overrides.api.rules.docs/excess-paragraph-words.max",
            "this limit applies to the whole project",
        ),
        (
            "rules: {docs/excess-instruction-words: {max: 500}}\noverrides:\n"
            "    api: {match: app, rules: {docs/excess-instruction-words: {max: 1}}}",
            "overrides.api.rules.docs/excess-instruction-words.max",
            "this limit applies to the whole project",
        ),
    ],
)
def test_a_max_is_validated_where_it_is_written(
    tmp_path: Path, policy: str, location: str, message: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 3\nproject: {{root_packages: [app]}}\n{policy}\n",
            "app/__init__.py": "",
        },
    )

    with pytest.raises(ConfigError, match=re.escape(message)) as caught:
        check(root)

    assert location in {issue.path for issue in caught.value.issues}


def test_a_package_max_refines_the_root_limit_and_keeps_its_severity(
    tmp_path: Path,
) -> None:
    source = "def wide(a, b, c):\n    return a\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 3
project: {root_packages: [app]}
rules: {complexity/excess-positional-parameters: {severity: error, max: 2}}
overrides:
  legacy:
    match: app.legacy
    rules: {complexity/excess-positional-parameters: {max: 3}}
""",
            "app/__init__.py": "",
            "app/core.py": source,
            "app/legacy/__init__.py": "",
            "app/legacy/core.py": source,
        },
    )

    assert [(v.path, v.severity) for v in violations(root)] == [
        ("app/core.py", Severity.ERROR)
    ]


def test_retired_smt_code_is_a_config_error_naming_its_family_code(
    tmp_path: Path,
) -> None:
    root = _project(tmp_path, "rules: {SMT316: error}\n")

    with pytest.raises(
        ConfigError, match='renamed to "visibility/prefer-private-symbol"'
    ):
        check(root)


def test_status_tells_project_wide_scoped_off_and_missing_policy_apart(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": """\
version: 3
project: {root_packages: [app]}
rules: {complexity/excess-positional-parameters: error}
overrides:
  api: {match: app, rules: {visibility/prefer-private-symbol: warning}}
""",
            "app/__init__.py": "",
        },
    )
    rules = build_rule_set()
    settings = RuleSettings(rules, load_config(tmp_path / "smelt.yml"))

    statuses = {
        code: settings.status(rule)
        for code in (
            "complexity/excess-positional-parameters",
            "visibility/prefer-private-symbol",
            "modeling/anonymous-tuple-record",
            "architecture/forbidden-layer-dependency",
        )
        if (rule := rules.lookup(code)) is not None
    }

    assert statuses == {
        "complexity/excess-positional-parameters": RuleStatus("on", "error"),
        "visibility/prefer-private-symbol": RuleStatus("scoped"),
        "modeling/anonymous-tuple-record": RuleStatus("off"),
        "architecture/forbidden-layer-dependency": RuleStatus("needs policy"),
    }


def test_catalog_status_applies_without_a_configuration() -> None:
    rules = build_rule_set()

    statuses = [
        catalog_status(rule)
        for code in (
            "architecture/unknown-layer",
            "architecture/forbidden-layer-dependency",
            "modeling/anonymous-tuple-record",
        )
        if (rule := rules.lookup(code)) is not None
    ]

    assert statuses == [
        RuleStatus("on", "error"),
        RuleStatus("needs policy"),
        RuleStatus("off"),
    ]


@pytest.mark.parametrize(
    ("code", "usage"),
    [
        (
            "complexity/excess-positional-parameters",
            RuleUsage(
                "rules: {complexity/excess-positional-parameters: "
                "{severity: warning, max: 5}}",
                ("max (default 5)", "overrides"),
                None,
            ),
        ),
        (
            "tests/excess-patches",
            RuleUsage(
                "rules: {tests/excess-patches: {severity: error, max: <n>}}",
                ("max (required)", "tests.quality_exclude"),
                "The tests/excess-patches entry sets max, including zero.",
            ),
        ),
        (
            "architecture/unknown-layer",
            RuleUsage(
                "on by default; turn it off with rules: {architecture/unknown-layer: off}",
                ("architecture.layers", "architecture.layers.<layer>.modules"),
                None,
            ),
        ),
    ],
)
def test_rule_usage_names_the_entry_options_and_required_policy(
    code: str, usage: RuleUsage
) -> None:
    rule = build_rule_set().lookup(code)
    assert rule is not None

    assert rule_usage(rule) == usage


def test_billing_example_activates_declared_policies_without_leaking_scoped_rules(
    tmp_path: Path, pytestconfig: pytest.Config
) -> None:
    example = pytestconfig.rootpath / "docs/proposals/billing-v3.yml"
    write_project(
        tmp_path,
        {
            "smelt.yml": example.read_text(encoding="utf-8"),
            "tests/domain/test_customer.py": "",
            "src/billing/__init__.py": "",
            "src/billing/domain/__init__.py": "",
            "src/billing/application/__init__.py": "",
            "src/billing/adapters/__init__.py": "",
            "src/billing/adapters/http/__init__.py": "",
            "src/billing/domain/customer.py": "import requests\nimport billing.application\n",
        },
    )
    loaded = load_config(tmp_path / "smelt.yml")
    rules = build_rule_set()
    settings = RuleSettings(rules, loaded)
    outcome = check(tmp_path)
    assert loaded.config.structure.imports is not None
    assert loaded.config.structure.imports.style == "absolute"
    assert loaded.config.structure.anonymous_dict_min_keys == 4
    assert loaded.config.overrides["domain"].style.dataclass_options == [
        "slots",
        "frozen",
    ]
    assert {
        item.target_module
        for item in outcome.report.violations
        if item.rule == "architecture/forbidden-layer-dependency"
    } == {"requests", "billing.application"}
    scoped = rules.lookup("pydantic/prefer-model")
    assert scoped is not None
    assert settings.severity(scoped, outcome.context, "billing.domain") is None
    assert (
        settings.severity(scoped, outcome.context, "billing.adapters.http")
        == Severity.WARNING
    )


@pytest.mark.parametrize(
    ("inherited", "expected"),
    [("", Severity.WARNING), ("error", Severity.ERROR), ("off", None)],
)
def test_parameter_only_entry_preserves_inherited_level_or_uses_catalog(
    tmp_path: Path, inherited: str, expected: Severity | None
) -> None:
    name = "complexity/excess-positional-parameters"
    write_project(
        tmp_path,
        {
            "base.yml": f"rules: {{{name}: {inherited}}}\n" if inherited else "{}\n",
            "smelt.yml": f"version: 3\nextends: base.yml\nproject: {{root_packages: [app]}}\nrules: {{{name}: {{max: 0}}}}\n",
            "app/__init__.py": "def run(value): return value\n",
        },
    )
    assert _severities(tmp_path).get(name) == expected
    assert (
        load_config(tmp_path / "smelt.yml").config.structure.max_positional_parameters
        == 0
    )
    assert [(v.code, v.severity) for v in violations(tmp_path)] == (
        [(name, expected)] if expected else []
    )
