from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


def test_case_loop_review_remains_an_opt_in_hint(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nproject:\n  root_packages:\n  - app\nrules:\n  tests/independent-case-loop: hint\n",
            "app/__init__.py": "",
            "tests/test_selection.py": "def test_selection():\n    for path in ['app/a.py', 'app/b.py']:\n        selected = select(path)\n        assert selected == ['app']",
        },
    )
    [finding] = violations(tmp_path)
    assert finding.code == "tests/independent-case-loop"
    assert finding.severity.value == "hint"
    assert finding.line == 2
    assert finding.expected is not None
    assert finding.expected["cases"] == 2


PARAMETER_BRANCH_POLICY = """
    version: 2
    project:
      root_packages: [app]
    rules:
      tests/parameter-dependent-branch: hint
    """


def test_parameter_branch_reports_outcomes_checked_for_some_cases(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PARAMETER_BRANCH_POLICY,
            "app/__init__.py": "",
            "tests/test_delete.py": """
                import pytest
                from pytest import mark


                @pytest.mark.parametrize("kind", ["file", "directory"])
                def test_condition(kind):
                    request = delete(kind)
                    assert request.method == "DELETE"
                    if kind == "directory":
                        assert request.params["recursive"] == "true"


                @mark.parametrize(("case", "fails"), [(1, False), (2, True)])
                @pytest.mark.parametrize(argnames="recursive", argvalues=[True, False])
                async def test_nested_branches(case, fails, recursive):
                    params = {}
                    if recursive:
                        params["recursive"] = "true"
                    async with client() as http:
                        if fails:
                            with pytest.raises(ValueError):
                                await http.delete(case, params=params)
                        else:
                            assert await http.delete(case, params=params)


                @pytest.mark.parametrize("case", [first, second])
                def test_match(case):
                    result = run(case.source)
                    match case.kind:
                        case "error":
                            assert result.failed
                        case _:
                            assert result.value == case.expected
                """,
        },
    )
    found = violations(tmp_path)
    assert [(item.code, item.line) for item in found] == [
        ("tests/parameter-dependent-branch", 9),
        ("tests/parameter-dependent-branch", 20),
        ("tests/parameter-dependent-branch", 30),
    ]
    assert found[0].expected == {
        "test": "test_condition",
        "parameters": ["kind"],
        "branches": [
            {"line": 9, "kind": "if", "parameters": ["kind"], "guards_outcome": True}
        ],
    }
    assert found[1].expected is not None
    assert found[1].expected["parameters"] == ["fails"]
    assert found[1].expected["branches"] == [
        {
            "line": 17,
            "kind": "if",
            "parameters": ["recursive"],
            "guards_outcome": False,
        },
        {"line": 20, "kind": "if", "parameters": ["fails"], "guards_outcome": True},
    ]
    assert found[2].expected is not None
    assert found[2].expected["branches"][0]["kind"] == "match"


def test_parameter_branch_keeps_shared_checks_and_unknown_conditions(
    tmp_path: Path,
) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": PARAMETER_BRANCH_POLICY,
            "app/__init__.py": "",
            "tests/conftest.py": """
                import pytest


                @pytest.fixture
                def account(request):
                    return request.param
                """,
            "tests/test_valid.py": """
                import pytest


                @pytest.mark.parametrize("recursive", [True, False])
                def test_setup_branch(recursive):
                    params = {}
                    if recursive:
                        params["recursive"] = "true"
                    assert delete(params).status == 204


                @pytest.mark.parametrize(("kind", "expected"), [("a", 1), ("b", 2)])
                def test_expected_value(kind, expected):
                    assert load(kind) == (expected if kind == "a" else -expected)


                @pytest.mark.parametrize("kind", ["a", "b"])
                def test_result_branch(kind):
                    result = load(kind)
                    if result.partial and kind == "a":
                        assert result.rest
                    assert result.done


                @pytest.mark.parametrize("kind", ["a", "b"])
                def test_rebound(kind):
                    kind = normalize(kind)
                    if kind == "a":
                        assert load(kind)
                    assert kind


                @pytest.mark.parametrize("account", ["a", "b"], indirect=True)
                def test_indirect(account):
                    if account:
                        assert account.active
                    assert account is not None


                @pytest.mark.parametrize("kind", ["a", "b"])
                def test_nested_definition(kind):
                    def check(result):
                        if kind == "a":
                            assert result
                    check(load(kind))
                    assert kind


                def test_unparametrized(kind):
                    if kind == "a":
                        assert load(kind)
                    assert kind
                """,
        },
    )
    assert violations(tmp_path) == []
