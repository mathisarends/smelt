from __future__ import annotations

from typing import TYPE_CHECKING

from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path


def test_case_loop_review_remains_an_opt_in_hint(tmp_path: Path) -> None:
    write_project(
        tmp_path,
        {
            "smelt.yml": "version: 3\nproject:\n  root_packages:\n  - app\nrules:\n  tests/independent-case-loop: hint\n",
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
    version: 3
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


def _case_project(root: Path, rules: str, source: str) -> Path:
    return write_project(
        root,
        {
            "smelt.yml": f"version: 4\nproject: {{root_packages: [app]}}\nrules:\n  {rules}\n",
            "app/__init__.py": "",
            "tests/test_cases.py": source,
        },
    )


def test_missing_case_id_groups_only_unnamed_container_rows(tmp_path: Path) -> None:
    root = _case_project(
        tmp_path,
        "tests/missing-case-id: hint",
        """
        from pytest import mark as cases, param as row

        @cases.parametrize(
            argnames=("items", "expected"),
            argvalues=[
                ([], {}),
                row([7], {7: 1}, id="one-sample"),
                row([7, 7], {7: 2}),
                ("text", {}),
            ],
        )
        def test_counts(items, expected):
            assert count(items) == expected
        """,
    )
    [finding] = violations(root)
    assert (finding.code, finding.line, finding.column) == (
        "tests/missing-case-id",
        3,
        1,
    )
    assert finding.expected == {
        "test": "test_counts",
        "parameters": ["items", "expected"],
        "cases": 4,
        "affected": 2,
        "rows": [{"line": 6, "column": 9}, {"line": 8, "column": 9}],
    }
    assert (
        finding.hint
        == "Name the difference between these cases with pytest.param(..., id=...)."
    )


def test_case_id_distinguishes_tuple_values_from_columns(tmp_path: Path) -> None:
    root = _case_project(
        tmp_path,
        "tests/missing-case-id: hint",
        """
        import pytest as pt

        @pt.mark.parametrize("pair", ((1, 2), (3, 4)))
        def test_pair(pair): ...

        @pt.mark.parametrize("left,right", [(1, 2), (3, 4)])
        def test_columns(left, right): ...

        @pt.mark.parametrize(("item",), [("a",), ("b",)])
        def test_single_column(item): ...

        @pt.mark.parametrize("samples", [[], [7]])
        def test_stdev_requires_two_samples(samples): ...

        @pt.mark.parametrize("item", [{1}, {2}])
        def test_sets(item): ...
        """,
    )
    assert [item.line for item in violations(root)] == [3, 12, 15]


def test_case_id_length_limit_counts_characters_or_bytes_only_when_set(
    tmp_path: Path,
) -> None:
    source = """
        import pytest

        @pytest.mark.parametrize("text", ["\\u00e9bcd", "abcde", "abcdef"])
        def test_text(text): ...

        @pytest.mark.parametrize("data", [b"1234", b"12345", b"123456"])
        def test_bytes(data): ...

        @pytest.mark.parametrize("text", ["abcd", "abcde"])
        def test_one_long_row(text): ...

        @pytest.mark.parametrize("a,b", [("abcde", "abcde"), ("abcdef", "abcdef")])
        def test_two_columns(a, b): ...
        """
    assert (
        violations(_case_project(tmp_path, "tests/missing-case-id: hint", source)) == []
    )
    root = _case_project(
        tmp_path, "tests/missing-case-id: {max_string_length: 4}", source
    )
    assert [
        (item.line, item.expected and item.expected["affected"])
        for item in violations(root)
    ] == [(3, 2), (6, 2)]


def test_case_id_skips_named_indirect_and_ambiguous_tables(tmp_path: Path) -> None:
    root = _case_project(
        tmp_path,
        "tests/missing-case-id: hint",
        """
        import pytest

        @pytest.mark.parametrize("x", [[], [7]], ids=describe)
        def test_ids(x): ...

        @pytest.mark.parametrize("x", [pytest.param([], id="empty"), [7]])
        def test_named(x): ...

        @pytest.mark.parametrize("x", [[], [7]], indirect=True)
        def test_indirect(x): ...

        @pytest.mark.parametrize("x", [[], [7]], True)
        def test_positional_indirect(x): ...

        @pytest.mark.parametrize("x", [[], [7]], False, ["empty", "one"])
        def test_positional_ids(x): ...

        @pytest.mark.parametrize("x", [[], [7], *others])
        def test_unpack(x): ...

        @pytest.mark.parametrize(("x", "y"), [([], []), ([7], []), ([],)])
        def test_arity(x, y): ...

        @pytest.mark.parametrize("x", [[], [7]], **options)
        def test_dynamic_options(x): ...

        @pytest.mark.parametrize("x", ["GET", "POST"])
        def test_scalar(x): ...

        @pytest.mark.parametrize("x", [15])
        def test_fixed(x): ...

        pytest = custom
        @pytest.mark.parametrize("x", [[], [7]])
        def test_shadowed(x): ...
        """,
    )
    assert violations(root) == []


def test_case_id_respects_custom_id_hooks_only_in_their_subtree(tmp_path: Path) -> None:
    source = """
        import pytest
        @pytest.mark.parametrize("samples", [[], [7]])
        def test_stdev(samples): ...
        """
    root = _case_project(tmp_path, "tests/missing-case-id: hint", source)
    write_project(
        root,
        {
            "tests/custom/conftest.py": "def pytest_make_parametrize_id(config, val): ...",
            "tests/custom/nested/test_cases.py": source,
        },
    )
    [finding] = violations(root)
    assert finding.path == "tests/test_cases.py"


def test_redundant_parametrization_points_at_a_fixed_direct_value(
    tmp_path: Path,
) -> None:
    root = _case_project(
        tmp_path,
        "tests/redundant-parametrization: hint",
        """
        from pytest import mark as cases

        @cases.parametrize(argnames="value", argvalues=[15])
        def test_integer_root_rounds_down(value):
            assert isqrt(value) == 3
        """,
    )
    [finding] = violations(root)
    assert (finding.code, finding.line) == ("tests/redundant-parametrization", 3)
    assert finding.expected == {
        "test": "test_integer_root_rounds_down",
        "parameters": ["value"],
        "cases": 1,
        "affected": 1,
        "rows": [{"line": 3, "column": 49}],
    }
    assert (
        finding.hint == "Move the fixed value into the test and remove its parameter."
    )


def test_redundant_parametrization_preserves_case_identity_and_setup(
    tmp_path: Path,
) -> None:
    root = _case_project(
        tmp_path,
        "tests/redundant-parametrization: hint",
        """
        import pytest as pt

        @pt.mark.parametrize("x", [pt.param(1)])
        def test_wrapper(x): ...

        @pt.mark.parametrize("x", [1], ids=["one"])
        def test_ids(x): ...

        @pt.mark.parametrize("x", [1], indirect=False)
        def test_option(x): ...

        @pt.mark.parametrize("x", [1])
        @pt.mark.parametrize("y", [2, 3])
        def test_stacked(x, y): ...

        @pt.mark.skip(reason="unavailable")
        @pt.mark.parametrize("x", [1])
        def test_mark(x): ...

        @pt.mark.parametrize("x", [1])
        def test_request(x, request): ...

        @pt.mark.parametrize("account", [1])
        def test_fixture(account): ...

        @pt.mark.parametrize("x", [make_value()])
        def test_dynamic(x): ...

        @pt.mark.parametrize("x", [[1]])
        def test_container(x): ...

        @pt.mark.parametrize("x", [[], [7]])
        def test_two_rows(x): ...

        pt = custom
        @pt.mark.parametrize("x", [1])
        def test_shadowed(x): ...
        """,
    )
    write_project(
        root,
        {
            "tests/conftest.py": """
        import pytest
        @pytest.fixture(name="account")
        def registered(): ...
        """
        },
    )
    assert violations(root) == []


EXPECTED_VALUES = (
    "tests/parameter-dependent-branch: {severity: hint, expected_values: true}"
)


def test_conditional_expected_value_is_an_opt_in_review(tmp_path: Path) -> None:
    source = r"""
        import pytest

        @pytest.mark.parametrize("keep_ends", [False, True])
        def test_splitlines_respects_keep_ends(keep_ends):
            [line] = "lime\n".splitlines(keepends=keep_ends)
            assert line == ("lime\n" if keep_ends else "lime")

        @pytest.mark.parametrize(
            ("keep_ends", "expected_line"),
            [(False, "lime"), (True, "lime\n")],
        )
        def test_splitlines_with_expected_line(keep_ends, expected_line):
            [line] = "lime\n".splitlines(keepends=keep_ends)
            assert line == expected_line
        """
    default = _case_project(tmp_path, "tests/parameter-dependent-branch: hint", source)
    assert violations(default) == []
    [finding] = violations(
        _case_project(
            tmp_path,
            "tests/parameter-dependent-branch: {expected_values: true}",
            source,
        )
    )
    assert (finding.code, finding.line, finding.column) == (
        "tests/parameter-dependent-branch",
        6,
        21,
    )
    assert finding.expected == {
        "test": "test_splitlines_respects_keep_ends",
        "parameters": ["keep_ends"],
        "kind": "expected_value",
        "expressions": [{"line": 6, "column": 21, "parameters": ["keep_ends"]}],
    }
    assert (
        finding.hint
        == "Pass the expected value beside its input and compare against that parameter."
    )


def test_conditional_expectations_group_direct_and_single_use_values(
    tmp_path: Path,
) -> None:
    root = _case_project(
        tmp_path,
        EXPECTED_VALUES,
        """
        from pytest import mark as cases

        @cases.parametrize("fail_on", ["warning", "error"])
        @cases.parametrize(argnames="strict", argvalues=[True, False])
        def test_exit(fail_on, strict):
            expected = 1 if strict and fail_on == "warning" else 0
            result = run(fail_on, strict)
            assert result.code == expected
            assert result.flag is (True if strict else None)
        """,
    )
    [finding] = violations(root)
    assert finding.line == 6
    assert finding.expected is not None
    assert finding.expected["expressions"] == [
        {"line": 6, "column": 16, "parameters": ["fail_on", "strict"]},
        {"line": 9, "column": 28, "parameters": ["strict"]},
    ]


def test_guarded_assertion_takes_precedence_over_conditional_value(
    tmp_path: Path,
) -> None:
    root = _case_project(
        tmp_path,
        EXPECTED_VALUES,
        """
        import pytest

        @pytest.mark.parametrize("flag", [True, False])
        def test_guard(flag):
            assert status(flag) == (1 if flag else 2)
            if flag:
                assert ready()
        """,
    )
    [finding] = violations(root)
    assert finding.line == 6
    assert finding.expected is not None
    assert finding.expected["branches"][0]["kind"] == "if"


def test_expected_value_skips_computed_inputs_and_ambiguous_locals(
    tmp_path: Path,
) -> None:
    root = _case_project(
        tmp_path,
        EXPECTED_VALUES,
        """
        import pytest

        @pytest.mark.parametrize("flag", [True, False])
        def test_unknown(flag, other):
            result = run(1 if flag else 2)
            assert result == (1 if flag and other else 2)
            assert result == (1 if result else 2)
            assert result == (1 if check(flag) else 2)
            assert result == (1 if flag.active else 2)
            assert result == (1 if flag[0] else 2)
            assert result == (1 if (flag if flag else False) else 2)
            assert result == (1 if flag else 1)
            assert result == (other if flag else -other)
            assert result is ("a" if flag else "b")
            assert 0 < result == (1 if flag else 2)

        @pytest.mark.parametrize("flag", [True, False])
        def test_rebound(flag):
            flag = normalize(flag)
            assert run(flag) == (1 if flag else 2)

        @pytest.mark.parametrize("flag", [True, False], indirect=True)
        def test_indirect(flag):
            assert run(flag) == (1 if flag else 2)

        @pytest.mark.parametrize("flag", [True, False])
        def test_inner(flag):
            def check():
                assert read() == (1 if flag else 2)
            check()

        @pytest.mark.parametrize("flag", [True, False])
        def test_locals(flag, other):
            shared = 1 if flag else 2
            assert run(shared) == shared
            rebound = 1 if flag else 2
            rebound = normalize()
            assert run(flag) == rebound
            if other:
                partial = 1 if flag else 2
            assert run(flag) == partial
            escaped = 1 if flag else 2
            consume(escaped)
            assert run(flag) == escaped
        """,
    )
    assert violations(root) == []
