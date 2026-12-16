from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from smelt.config import load_config
from smelt.diagnostics.legacy_codes import V2_NAMES
from smelt.engine.rule_migration import RuleReview, review_rules
from smelt.rules.registry import build_rule_set
from smelt.rules.renames import migration_catalog, v2_rule_names, v3_rule_name
from tests.helpers import MEMBER_ARCHITECTURES, write_project

# Rules introduced after the v3 cutover have no previous name to migrate from.
_ADDED_AFTER_V3 = {"complexity/unused-definition", "docs/excess-instruction-words"}


def test_catalog_decision_covers_every_builtin_once() -> None:
    document = Path(__file__).parents[2] / "docs/proposals/rule-catalog.md"
    rows = re.findall(
        r"\| \[([A-Z]+\d+)\]\([^)]+\) \| .([^| ]+?). \| .([^| ]+?). \|",
        document.read_text(encoding="utf-8"),
    )
    rules = build_rule_set().rules
    actual = [(code, name, v3_rule_name(name)) for code, name in V2_NAMES.items()]
    assert {target for _, _, target in actual} == {
        rule.name for rule in rules
    } - _ADDED_AFTER_V3
    assert sorted(rows) == sorted(actual)
    targets = Counter(name for _, _, name in actual)
    assert len(targets) == 114
    assert len({name.split("/")[0] for name in targets}) == 11
    assert {name: count for name, count in targets.items() if count > 1} == {
        "visibility/prefer-private-symbol": 5,
        "architecture/forbidden-layer-dependency": 2,
        "layout/module-name-convention": 2,
        "typing/implicit-keyword-contract": 2,
        "frameworks/fastapi-canon-contract-in-router": 2,
    }


def _review(root: Path, policy: str, *, source: str = "") -> RuleReview:
    write_project(
        root,
        {
            "smelt.yml": "version: 3\nproject: {root_packages: [app]}\n" + policy,
            "app/__init__.py": source,
        },
    )
    return review_rules(load_config(root / "smelt.yml"))


def test_inherited_settings_are_resolved_before_collapsing_each_package(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "base.yml": "version: 3\nrules: {TYP011: error, IDM011: warning}\n",
            "app/domain/__init__.py": "",
            "app/domain/quiet/__init__.py": "",
            "app/other/__init__.py": "",
        },
    )
    result = _review(
        tmp_path,
        """extends: [base.yml]
rules: {TYP011: on}
overrides:
  domain: {match: app.domain, rules: {IDM011: error}}
  quiet: {match: app.domain.quiet, rules: {TYP011: off, IDM011: off}}
""",
    )
    assert result.changes == (
        "root: typing/implicit-keyword-contract: warning",
        "package app.domain.quiet: typing/implicit-keyword-contract: off",
    )
    [issue] = result.decisions
    assert (
        "package app.domain: choose one severity for typing/implicit-keyword-contract"
        in issue
    )
    assert "typing/unstructured-kwargs=warning" in issue
    assert "idioms/implicit-keyword-arguments=error" in issue


def test_attribute_policy_alone_cannot_opt_in_to_the_other_reviews(
    tmp_path: Path,
) -> None:
    result = _review(tmp_path, "style: {public_attribute_boundary: module}\n")
    [issue] = result.decisions
    assert "visibility/prefer-private-symbol" in issue
    assert "visibility/internal-public-attribute=warning" in issue
    assert "visibility/test-only-public-function=off" in issue


def test_internal_layer_policy_does_not_invent_external_restrictions(
    tmp_path: Path,
) -> None:
    result = _review(
        tmp_path,
        """architecture:
  layers:
    domain: {modules: [app], may_depend_on: []}
style: {forbidden_names: [utils]}
""",
    )
    assert result.decisions == ()
    assert result.changes == (
        "root: architecture/forbidden-layer-dependency: error",
        "root: layout/module-name-convention: error",
    )


def test_workspace_prerequisites_and_severities_belong_to_the_owning_member(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            **MEMBER_ARCHITECTURES,
            "packages/core/smelt.yml": MEMBER_ARCHITECTURES[
                "packages/core/smelt.yml"
            ].rstrip()
            + "\n        rules: {TYP011: warning}\n",
        },
    )
    result = review_rules(load_config(tmp_path / "services/api/smelt.yml"))
    assert (
        "member services/api: architecture/forbidden-layer-dependency: error"
        in result.changes
    )
    assert (
        "member packages/core: architecture/forbidden-layer-dependency: error"
        in result.changes
    )
    [issue] = result.decisions
    assert issue.startswith(
        "member packages/core: choose one severity for typing/implicit-keyword-contract"
    )


def test_exception_of_a_workspace_member_names_its_owner(tmp_path: Path) -> None:
    root = dict(MEMBER_ARCHITECTURES)
    root["smelt.yml"] += "ignore: [{rule: IMP004, paths: [src/**], reason: Cycle}]\n"
    exception = "{rule: LAY003, paths: [src/core/_log.py], reason: Logging}"
    root["packages/core/smelt.yml"] = (
        root["packages/core/smelt.yml"].rstrip() + f"\n        ignore: [{exception}]\n"
    )
    write_project(tmp_path, root)
    result = review_rules(load_config(tmp_path / "smelt.yml"))
    assert "ignore[0].rule: IMP004 -> api/prefer-facade-import" in result.changes
    assert any(
        issue.startswith("members.packages/core.ignore[0].rule: LAY003")
        for issue in result.decisions
    )


def test_review_does_not_broaden_scoped_exceptions_or_family_caps(
    tmp_path: Path,
) -> None:
    result = _review(
        tmp_path,
        """rules: {visibility: off, IMP004: warning}
ignore:
  - {rule: VIS009, paths: [app/*.py], reason: Only test consumers}
  - {rule: IMP004, modules: [app], reason: Cycle}
  - {rule: imports, modules: [app], reason: Legacy}
""",
    )
    assert "smelt.yml rules: IMP004 -> api/prefer-facade-import" in result.changes
    assert "ignore[1].rule: IMP004 -> api/prefer-facade-import" in result.changes
    assert any(
        "changed membership of visibility" in issue for issue in result.decisions
    )
    assert any(
        "ignore[0].rule: VIS009" in issue and "Only test consumers" in issue
        for issue in result.decisions
    )
    assert any(
        "ignore[2].rule: review the scope of imports" in issue
        for issue in result.decisions
    )


@pytest.mark.parametrize(
    ("directive", "detail"),
    [
        ("ignore[VIS009] -- Plugin API", "visibility/prefer-private-symbol"),
        ("ignore-file[IMP004] -- Generated", "file exception"),
        ("ignore[visibility] -- External", "replace visibility with a full rule name"),
        ("ignore", "one full rule"),
        ("ignore[IMP004] --  ", "add a reason"),
    ],
)
def test_comments_require_review_without_matching_strings(
    tmp_path: Path, directive: str, detail: str
) -> None:
    source = f'example = "# smelt: ignore"\nvalue = 1  # smelt: {directive}\n'
    result = _review(tmp_path, "", source=source)
    [issue] = result.decisions
    assert "app/__init__.py:2" in issue
    assert detail in issue
    assert (tmp_path / "app/__init__.py").read_text(encoding="utf-8") == source


_RECORDED = (
    '{"version": 2, "violations": [{"rule": "ARC001", "fingerprints": ["0a1b"]}]}'
)


@pytest.mark.parametrize(
    ("baseline", "decisions"),
    [
        (_RECORDED, 1),
        ('{"version": 2, "violations": []}', 0),
        ('{"version": 3, "violations": []}', 0),
        (None, 0),
    ],
)
def test_only_a_baseline_with_old_findings_requires_review(
    tmp_path: Path, baseline: str | None, decisions: int
) -> None:
    if baseline is not None:
        (tmp_path / "accepted.json").write_text(baseline, encoding="utf-8")
    result = _review(tmp_path, "debt: accepted.json\n")
    assert len(result.decisions) == decisions
    for decision in result.decisions:
        assert "accepted.json" in decision
        assert "remove the file and its debt setting" in decision


@pytest.mark.parametrize(
    "retired",
    # The migration splits a selector of several rules before the review.
    sorted(key for key in migration_catalog() if not v2_rule_names(key)),
)
def test_review_resolves_every_selector_retired_before_v3(
    tmp_path: Path, retired: str
) -> None:
    result = _review(tmp_path, f"rules: {{{retired}: off}}\n")
    assert result.decisions == ()


def test_review_names_the_v3_rule_of_a_selector_renamed_within_v2(
    tmp_path: Path,
) -> None:
    result = _review(
        tmp_path,
        """rules: {modeling/forbidden-base-class-affix: warning}
ignore:
  - {rule: complexity/complex-comprehension, modules: [app], reason: Generated}
  - {rule: private-module-import, modules: [app], reason: Plugin}
""",
    )
    assert result.decisions == ()
    assert result.changes == (
        "smelt.yml rules: modeling/forbidden-base-class-affix -> modeling/forbidden-class-affix",
        "ignore[0].rule: complexity/complex-comprehension -> complexity/excess-comprehension-steps",
        "ignore[1].rule: private-module-import -> api/forbidden-module-import",
    )


def test_new_api_family_reserves_its_namespace_without_absorbing_plugin_rules(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "local.py": """
        from smelt.rules import Rule, calls

        rules = [Rule(name="api/prefer-facade-import", match=calls.to("time.time"), message="Clock", guide="Use clock().")]
    """
        },
    )
    result = _review(
        tmp_path, "plugins: [local.py]\nrules: {api/prefer-facade-import: error}\n"
    )
    assert result.changes == ()
    assert result.decisions == (
        "plugins: move api/prefer-facade-import out of the new built-in api family",
    )


def test_same_severity_on_internal_and_external_dependencies_is_one_choice(
    tmp_path: Path,
) -> None:
    result = _review(
        tmp_path,
        """architecture:
  layers:
    domain: {modules: [app], may_depend_on: [], third_party: {default: deny}}
rules: {ARC001: on, ARC003: error}
""",
    )
    assert result.changes == ("root: architecture/forbidden-layer-dependency: error",)
    assert result.decisions == ()


def test_layer_severities_cannot_be_collapsed_when_both_policies_apply(
    tmp_path: Path,
) -> None:
    result = _review(
        tmp_path,
        """architecture:
  layers:
    domain: {modules: [app], may_depend_on: [], third_party: {default: deny}}
rules: {ARC001: error, ARC003: off}
""",
    )
    [issue] = result.decisions
    assert "architecture/forbidden-third-party-import=off" in issue
    assert "architecture/layer-boundary=error" in issue
