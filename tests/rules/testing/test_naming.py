from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError, load_config
from smelt.diagnostics.violation import Severity
from smelt.engine.guide import build_guide, resolve_guide_target
from smelt.engine.native_core import project_context
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.diagnostics.violation import Violation

ISSUE = "^test_issue_[0-9]+_"
NUMBERED = "^test_[0-9]{3}_"
NAMES = """\
def test_issue_42_example(): assert value
def test_suffix_returns_only_the_last_extension(): assert value
def test_314_handles_forward_references(): assert value
def test_rejects_issue_42_as_input(): assert value
"""


def _review(
    root: Path, source: str, *patterns: str, tests: str = "{}"
) -> list[Violation]:
    listed = ", ".join(f"'{pattern}'" for pattern in patterns)
    write_project(
        root,
        {
            "smelt.yml": (
                "version: 4\n"
                "project: {root_packages: [app], test_roots: [tests]}\n"
                f"tests: {tests}\n"
                "rules: {tests/name-convention: {severity: hint, "
                f"forbidden_patterns: [{listed}]}}}}\n"
            ),
            "app/__init__.py": "",
            "tests/test_paths.py": source,
        },
    )
    return violations(root)


def test_configured_prefix_is_reported_with_its_pattern(tmp_path: Path) -> None:
    [finding] = _review(tmp_path, NAMES, ISSUE)

    assert (finding.code, finding.line) == ("tests/name-convention", 1)
    assert finding.severity is Severity.HINT
    assert finding.message == (
        "test_issue_42_example matches the forbidden name pattern ^test_issue_[0-9]+_"
    )
    assert finding.expected == {
        "test": "test_issue_42_example",
        "name": "test_issue_42_example",
        "pattern": ISSUE,
    }
    assert finding.hint is not None
    assert finding.hint.startswith("Read the assertions and name the observable")


def test_name_is_reported_once_for_the_first_matching_pattern(tmp_path: Path) -> None:
    found = _review(tmp_path, NAMES, NUMBERED, "^test_issue_", ISSUE)

    assert [(item.line, (item.expected or {})["pattern"]) for item in found] == [
        (1, "^test_issue_"),
        (3, NUMBERED),
    ]


def test_methods_async_tests_and_decorated_tests_are_checked(tmp_path: Path) -> None:
    source = """\
import pytest

class TestPaths:
    def test_issue_1_method(self): assert value
    async def test_issue_2_method(self): assert value

async def test_issue_3_function(): assert value

@pytest.mark.parametrize("value", [1, 2])
def test_issue_4_table(value): assert value
"""

    found = _review(tmp_path, source, ISSUE)

    assert [(item.expected or {})["name"] for item in found] == [
        "test_issue_1_method",
        "test_issue_2_method",
        "test_issue_3_function",
        "test_issue_4_table",
    ]


def test_fixtures_helpers_and_nested_functions_are_not_tests(tmp_path: Path) -> None:
    source = """\
import pytest

@pytest.fixture
def test_issue_1_fixture(): return value

def issue_2_helper(): return value

def test_outcome():
    def test_issue_3_nested(): return value
    assert test_issue_3_nested()
"""

    assert _review(tmp_path, source, ISSUE, "^issue_") == []


def test_alternative_without_an_anchor_matches_only_from_the_start(
    tmp_path: Path,
) -> None:
    assert _review(tmp_path, NAMES, "^test_old_|issue_42") == []


def test_quality_exclusions_apply(tmp_path: Path) -> None:
    excluded = "{quality_exclude: [tests/test_paths.py]}"

    assert _review(tmp_path, NAMES, ISSUE, tests=excluded) == []


@pytest.mark.parametrize(
    "rules",
    [
        pytest.param("{}", id="absent"),
        pytest.param(
            f"{{tests/name-convention: {{severity: 'off', forbidden_patterns: ['{ISSUE}']}}}}",
            id="off",
        ),
    ],
)
def test_no_convention_applies_without_an_enabled_pattern(
    tmp_path: Path, rules: str
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 4\nproject: {{root_packages: [app]}}\nrules: {rules}\n",
            "app/__init__.py": "",
            "tests/test_paths.py": NAMES,
        },
    )

    codes = {finding.code for finding in violations(tmp_path)}

    assert "tests/name-convention" not in codes


def test_empty_pattern_list_is_a_configuration_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="lists at least one name pattern"):
        _review(tmp_path, NAMES)


@pytest.mark.parametrize(
    ("pattern", "message"),
    [
        pytest.param("test_issue_", "must start with", id="unanchored"),
        pytest.param("^test_(", "not a valid regular expression", id="invalid"),
        pytest.param("", "must start with", id="empty"),
    ],
)
def test_invalid_pattern_names_its_place_in_the_configuration(
    tmp_path: Path, pattern: str, message: str
) -> None:
    with pytest.raises(ConfigError, match=message) as caught:
        _review(tmp_path, NAMES, ISSUE, pattern)

    assert "tests/name-convention.forbidden_patterns[1]" in str(caught.value)


def test_guide_shows_the_patterns_of_the_project(tmp_path: Path) -> None:
    _review(tmp_path, NAMES, ISSUE, NUMBERED)
    loaded = load_config(tmp_path / "smelt.yml")
    context = project_context(loaded)
    target = resolve_guide_target(context, "tests/test_paths.py")

    [instruction] = [
        entry.instruction
        for entry in build_guide(context, target, loaded).entries
        if entry.code == "tests/name-convention"
    ]

    assert instruction == (
        "Name each test after its observable outcome and the relevant condition; "
        f"no test name may match {ISSUE} or {NUMBERED}"
    )
