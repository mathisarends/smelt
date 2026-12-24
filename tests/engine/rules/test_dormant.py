from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from smelt.engine.rules.dormant import DormantRule
from smelt.engine.rules.settings import RuleSettings, RuleStatus
from smelt.rules.registry import build_rule_set
from tests.helpers import instructions, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

EXCEPTION = "modeling/prefer-domain-exception"
EXPORT = "api/missing-facade-export"
PROJECT = "version: 4\nextends: [base.yml]\nproject: {root_packages: [app]}\n"
WORKSPACE = {
    "pyproject.toml": '[tool.uv.workspace]\nmembers = ["packages/*"]\n',
    "base.yml": f"rules: {{{EXPORT}: error}}\n",
    "smelt.yml": "version: 4\nextends: [base.yml]\nproject: {workspace: uv}\n",
    "packages/core/core/__init__.py": "",
    "packages/core/core/api/__init__.py": "",
}
EXPORT_POLICY = (
    "architecture:\n  packages: [{match: core.api, min_importers_to_export: 2}]\n"
)


def _settings(root: Path) -> RuleSettings:
    return RuleSettings(build_rule_set(lazy=True), load_config(root / "smelt.yml"))


def _status(settings: RuleSettings, name: str = EXCEPTION) -> RuleStatus:
    rule = settings.rules.lookup(name)
    assert rule is not None
    return settings.status(rule)


def _project(root: Path, extra: str = "", **bases: str) -> RuleSettings:
    files = {f"{name}.yml": text for name, text in bases.items()}
    files.setdefault("base.yml", f"rules: {{{EXCEPTION}: error}}\n")
    return _settings(
        write_project(
            root, files | {"smelt.yml": PROJECT + extra, "app/__init__.py": ""}
        )
    )


def test_an_inherited_rule_waits_for_the_policy_of_the_project(tmp_path: Path) -> None:
    settings = _project(tmp_path)

    assert settings.dormant == {
        EXCEPTION: DormantRule(
            EXCEPTION,
            "error",
            "base.yml",
            "style or a package override sets errors, including {}.",
        )
    }
    assert _status(settings) == RuleStatus("needs policy", "error")
    assert EXCEPTION not in settings.unconfigured_codes()


@pytest.mark.parametrize(
    ("base", "entry"),
    [
        pytest.param("warning", "warning", id="severity"),
        pytest.param(
            "{severity: warning, reason: Shared.}", "warning", id="with-a-reason"
        ),
        pytest.param("'on'", "warning", id="catalog-severity"),
    ],
)
@pytest.mark.parametrize(
    "policy",
    [
        pytest.param("style: {errors: {base: app.E}}\n", id="style"),
        pytest.param(
            "overrides: [{match: app, style: {errors: {base: app.E}}}]\n",
            id="package-override",
        ),
    ],
)
def test_a_declared_policy_wakes_the_rule_at_the_inherited_severity(
    tmp_path: Path, policy: str, *, base: str, entry: str
) -> None:
    settings = _project(tmp_path, policy, base=f"rules: {{{EXCEPTION}: {base}}}\n")

    assert _status(settings) == RuleStatus("on", entry)
    assert settings.dormant == {}


def test_the_policy_of_one_package_checks_only_that_package(tmp_path: Path) -> None:
    raising = "def f(): raise RuntimeError('x')\n"
    _project(
        tmp_path, "overrides: [{match: app.a, style: {errors: {base: app.a.E}}}]\n"
    )
    write_project(
        tmp_path,
        {
            "app/a/__init__.py": f"class E(Exception): ...\n{raising}",
            "app/b/__init__.py": raising,
        },
    )

    found = [item for item in violations(tmp_path) if item.rule == EXCEPTION]

    assert [(item.path, item.severity.value) for item in found] == [
        ("app/a/__init__.py", "error")
    ]


def test_a_parameter_that_is_the_policy_wakes_the_rule(tmp_path: Path) -> None:
    rule = "docs/excess-paragraph-words"
    base = f"rules: {{{rule}: warning}}\n"

    asleep = _project(tmp_path / "asleep", base=base)
    awake = _project(tmp_path / "awake", f"rules: {{{rule}: {{max: 60}}}}\n", base=base)

    assert _status(asleep, rule) == RuleStatus("needs policy", "warning")
    assert _status(awake, rule) == RuleStatus("on", "warning")


def test_the_last_of_several_bases_decides_the_dormant_severity(tmp_path: Path) -> None:
    settings = _project(
        tmp_path,
        base="extends: [first.yml, team/second.yml]\n",
        first=f"rules: {{{EXCEPTION}: error, {EXPORT}: 'off'}}\n",
        **{"team/second": f"rules: {{{EXCEPTION}: hint, {EXPORT}: error}}\n"},
    )

    assert {
        code: (item.severity, item.file) for code, item in settings.dormant.items()
    } == {
        EXCEPTION: ("hint", "team/second.yml"),
        EXPORT: ("error", "team/second.yml"),
    }


@pytest.mark.parametrize(
    "rules",
    [
        pytest.param(f"{EXCEPTION}: 'off'", id="rule"),
        pytest.param("modeling: 'off'", id="family"),
    ],
)
def test_a_rule_the_project_turns_off_is_off_and_not_dormant(
    tmp_path: Path, rules: str
) -> None:
    settings = _project(tmp_path, f"rules: {{{rules}}}\n")

    assert _status(settings) == RuleStatus("off")
    assert settings.dormant == {}


def test_a_family_cap_applies_before_and_after_the_rule_wakes(tmp_path: Path) -> None:
    cap = "rules: {modeling: hint}\n"

    asleep = _project(tmp_path / "asleep", cap)
    awake = _project(tmp_path / "awake", f"{cap}style: {{errors: {{base: app.E}}}}\n")

    assert _status(asleep) == RuleStatus("needs policy", "hint")
    assert asleep.dormant[EXCEPTION].file == "smelt.yml"
    assert _status(awake) == RuleStatus("on", "hint")


@pytest.mark.parametrize(
    ("base", "entry", "path"),
    [
        pytest.param("error", "error", f"rules.{EXCEPTION}", id="repeated"),
        pytest.param(
            "{severity: error, reason: Shared.}",
            "{severity: warning, reason: Ours.}",
            f"rules.{EXCEPTION}.severity",
            id="merged-mapping",
        ),
    ],
)
def test_an_entry_of_the_project_still_needs_the_policy(
    tmp_path: Path, base: str, entry: str, path: str
) -> None:
    with pytest.raises(ConfigError, match="policy is missing") as caught:
        _project(
            tmp_path,
            f"rules: {{{EXCEPTION}: {entry}}}\n",
            base=f"rules: {{{EXCEPTION}: {base}}}\n",
        )

    loaded = load_config(tmp_path / "smelt.yml")
    [issue] = loaded.explain_error(caught.value).issues
    assert (issue.source, issue.path) == ("smelt.yml", path)


def test_an_entry_in_a_package_override_still_needs_the_policy(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="policy is missing"):
        _project(
            tmp_path,
            f"overrides: [{{match: app, rules: {{{EXCEPTION}: error}}}}]\n",
        )


@pytest.mark.parametrize(
    ("file", "source"),
    [
        pytest.param("smelt.yml", "smelt.yml", id="root"),
        pytest.param("packages/core/smelt.yml", "packages/core/smelt.yml", id="member"),
    ],
)
def test_an_entry_of_a_workspace_root_or_member_still_needs_the_policy(
    tmp_path: Path, file: str, source: str
) -> None:
    write_project(tmp_path, WORKSPACE)
    path = tmp_path / file
    before = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(f"{before}rules: {{{EXPORT}: error}}\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="policy is missing") as caught:
        _settings(tmp_path)

    loaded = load_config(tmp_path / "smelt.yml")
    [issue] = loaded.explain_error(caught.value).issues
    assert (issue.source, issue.path) == (source, f"rules.{EXPORT}")


def test_the_policy_of_a_workspace_member_wakes_the_rule_of_the_root(
    tmp_path: Path,
) -> None:
    asleep = _settings(write_project(tmp_path / "asleep", WORKSPACE))
    awake = _settings(
        write_project(
            tmp_path / "awake", WORKSPACE | {"packages/core/smelt.yml": EXPORT_POLICY}
        )
    )

    assert _status(asleep, EXPORT) == RuleStatus("needs policy", "error")
    assert _status(awake, EXPORT) == RuleStatus("on", "error")


@pytest.mark.parametrize(
    "policy", [pytest.param("", id="dormant"), pytest.param(EXPORT_POLICY, id="awake")]
)
def test_a_member_gives_a_reason_to_turn_an_inherited_rule_off(
    tmp_path: Path, policy: str
) -> None:
    write_project(tmp_path, WORKSPACE)
    member = tmp_path / "packages/core/smelt.yml"
    member.write_text(f"{policy}rules: {{{EXPORT}: 'off'}}\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="lowering api/missing-facade-export"):
        _settings(tmp_path)

    member.write_text(
        f"{policy}rules: {{{EXPORT}: {{severity: 'off', reason: Internal.}}}}\n",
        encoding="utf-8",
    )
    assert bool(_settings(tmp_path).dormant) == (not policy)


def test_a_dormant_rule_gives_no_instruction(tmp_path: Path) -> None:
    _project(tmp_path / "asleep")
    _project(tmp_path / "awake", "style: {errors: {base: app.E}}\n")

    assert EXCEPTION not in instructions(tmp_path / "asleep", "app/__init__.py")
    assert EXCEPTION in instructions(tmp_path / "awake", "app/__init__.py")


def test_a_dormant_rule_names_what_it_waits_for() -> None:
    rule = DormantRule(EXPORT, "error", "base.yml", "A package API sets x.")

    assert rule.summary() == (
        f"{EXPORT} (error in base.yml) is dormant until a package API sets x"
    )
    assert json.loads(json.dumps(rule.to_json())) == {
        "rule": EXPORT,
        "severity": "error",
        "file": "base.yml",
        "waits_for": "a package API sets x",
    }
