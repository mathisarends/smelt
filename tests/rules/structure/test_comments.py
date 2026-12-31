from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import check, instructions, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.diagnostics.violation import Violation

CONFIG = "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n"
OPTIONS = CheckOptions(select=("layout/redundant-comment",))


def _source(root: Path, source: str, *, config: str = CONFIG) -> None:
    write_project(
        root, {"smelt.yml": config, "app/__init__.py": "", "app/orders.py": source}
    )


@pytest.mark.parametrize(
    ("source", "name", "line"),
    [
        ("# Get user by id\ndef get_user_by_id(user_id): ...\n", "get_user_by_id", 1),
        ("# Returns the users.\ndef users(): ...\n", "users", 1),
        ("# Creates an order\ndef create_order(): ...\n", "create_order", 1),
        ("# Order repository\nclass OrderRepository: ...\n", "OrderRepository", 1),
        ("# The HTTP client\nclass HTTPClient: ...\n", "HTTPClient", 1),
        ("# Max retries\nMAX_RETRIES = 3\n", "MAX_RETRIES", 1),
        ("# Timeout seconds\ntimeout_seconds: int = 5\n", "timeout_seconds", 1),
        (
            "import functools\n\n# Cached entries\n@functools.cache\ndef cached_entries(): ...\n",
            "cached_entries",
            3,
        ),
        (
            "class Orders:\n    # Get the total\n    def get_total(self): ...\n",
            "get_total",
            2,
        ),
        (
            "# Order\n# repository\nclass OrderRepository: ...\n",
            "OrderRepository",
            1,
        ),
    ],
)
def test_comments_that_restate_the_name_are_reported(
    tmp_path: Path, source: str, name: str, line: int
) -> None:
    _source(tmp_path, source)
    [finding] = violations(tmp_path, OPTIONS)
    assert (finding.code, finding.path, finding.line) == (
        "layout/redundant-comment",
        "app/orders.py",
        line,
    )
    assert finding.expected is not None
    assert (finding.expected["kind"], finding.expected["name"]) == ("comment", name)
    assert finding.hint is not None
    assert f"only repeats the name `{name}`" in finding.hint


@pytest.mark.parametrize(
    ("source", "name"),
    [
        (
            'class OrderRepository:\n    """Repository for orders."""\n',
            "OrderRepository",
        ),
        ('def get_user(user_id):\n    """Get the user."""\n', "get_user"),
        ('def entries():\n    """\n    Returns entries.\n    """\n', "entries"),
        ('"""Orders."""\n', "orders"),
    ],
)
def test_docstrings_that_restate_the_name_are_reported(
    tmp_path: Path, source: str, name: str
) -> None:
    _source(tmp_path, source)
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.expected is not None
    assert finding.expected["kind"] == "docstring"
    assert finding.expected["name"] == name
    assert finding.expected["required_docstring"] is None
    assert finding.hint is not None
    assert "remove the docstring" in finding.hint


@pytest.mark.parametrize(
    "source",
    [
        "# Cached because the upstream API is rate limited\ndef get_user_by_id(user_id): ...\n",
        "# seconds\ntimeout = 5\n",
        "# e.g. get_user(1)\ndef get_user(user_id): ...\n",
        "# See https://example.com/users\ndef users(): ...\n",
        "# noqa: E501\ndef users(): ...\n",
        "# type: ignore\nusers = []\n",
        "# pragma: no cover\ndef users(): ...\n",
        "# smelt: ignore[layout/redundant-comment] -- kept for the docs\ndef users(): ...\n",
        "# Copyright 2026 Example\n# License: MIT\ndef users(): ...\n",
        "# TODO(#12): users\ndef users(): ...\n",
        "# ---- users ----\ndef users(): ...\n",
        "# Helpers\ndef helper(): ...\n",
        "# users\n\ndef users(): ...\n",
        "def users(): ...  # users\n",
        "# Users who have not confirmed their email\ndef users(): ...\n",
        "x, y = 1, 2\n",
        'def get_user(user_id):\n    """Get the user.\n\n    Raises:\n        LookupError: when the user is unknown.\n    """\n',
        'class Orders:\n    """Orders by customer; archived orders are never returned."""\n',
    ],
)
def test_comments_that_add_information_are_not_reported(
    tmp_path: Path, source: str
) -> None:
    _source(tmp_path, source)
    assert violations(tmp_path, OPTIONS) == []


def test_required_module_docstring_is_reported_with_a_better_docstring_hint(
    tmp_path: Path,
) -> None:
    config = CONFIG + "style: {module_docstrings: require}\n"
    _source(tmp_path, '"""Orders."""\n', config=config)
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.expected is not None
    assert (
        finding.expected["required_docstring"] == "layout/module-docstring-convention"
    )
    assert finding.hint is not None
    assert "instead of removing it" in finding.hint


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            'from typing import Protocol\n\nclass Store(Protocol):\n    def save_order(self, order):\n        """Save the order."""\n',
            id="protocol",
        ),
        pytest.param(
            'from abc import ABC, abstractmethod\n\nclass Store(ABC):\n    @abstractmethod\n    def save_order(self, order):\n        """Save the order."""\n',
            id="abstract-method",
        ),
    ],
)
def test_an_interface_docstring_that_repeats_the_name_may_be_removed(
    tmp_path: Path, source: str
) -> None:
    _source(tmp_path, source)
    [finding] = violations(tmp_path, OPTIONS)
    assert finding.expected is not None
    assert finding.expected["required_docstring"] is None
    assert finding.hint is not None
    assert "or remove the docstring" in finding.hint


def test_opt_in_and_tests_are_not_reported(tmp_path: Path) -> None:
    source = "# Get user\ndef get_user(): ...\n"
    _source(tmp_path, source)
    write_project(tmp_path, {"tests/test_orders.py": source})
    assert violations(tmp_path) == []
    write_project(
        tmp_path, {"smelt.yml": CONFIG + "rules: {layout/redundant-comment: on}\n"}
    )
    assert [(v.code, v.path) for v in violations(tmp_path)] == [
        ("layout/redundant-comment", "app/orders.py")
    ]


FORBID = CONFIG + "style: {comments: forbid}\n"


def _forbidden(
    found: list[Violation],
) -> list[tuple[str | None, int | None, int | None]]:
    return [
        (v.path, v.line, v.end_line)
        for v in found
        if v.code == "layout/forbidden-comment"
    ]


@pytest.mark.parametrize(
    ("source", "lines", "kind"),
    [
        (
            "# Retry once because the SDK drops a request.\nx = 1\n",
            (1, 1),
            "standalone",
        ),
        ("TIMEOUT = 5  # seconds\n", (1, 1), "trailing"),
        ("def f():\n    # first\n    # second\n    return 1\n", (2, 3), "standalone"),
        ("# ---- orders ----\nx = 1\n", (1, 1), "standalone"),
        ("# x = compute()\nx = 1\n", (1, 1), "standalone"),
        ("# TODO: support refunds\nx = 1\n", (1, 1), "standalone"),
        ("# https://github.com/org/sdk/issues/412\nx = 1\n", (1, 1), "standalone"),
        ("x = 1  # see #412\n", (1, 1), "trailing"),
        (
            "# Regression for https://github.com/org/app/issues/181.\nx = 1\n",
            (1, 1),
            "standalone",
        ),
        ("url = page + '#1'  # \"#1\" opens the first page\n", (1, 1), "trailing"),
        ("x = []  # type: list[int]\n", (1, 1), "trailing"),
        ("# mypy: because the stubs are wrong\nx = 1\n", (1, 1), "standalone"),
        ("# pragma: the SDK is flaky\nx = 1\n", (1, 1), "standalone"),
        ("# Handles license keys for the store.\nx = 1\n", (1, 1), "standalone"),
    ],
)
def test_comments_are_reported_under_comments_forbid(
    tmp_path: Path, source: str, lines: tuple[int, int], kind: str
) -> None:
    _source(tmp_path, source, config=FORBID)

    [finding] = violations(tmp_path)

    assert (finding.code, finding.path, finding.line, finding.end_line) == (
        "layout/forbidden-comment",
        "app/orders.py",
        *lines,
    )
    assert finding.expected is not None
    assert finding.expected["kind"] == kind
    assert finding.expected["directive"] is False
    assert finding.hint is not None
    assert "a test named after the reason" in finding.hint


@pytest.mark.parametrize(
    "source",
    [
        "x = 1  # an old note  # noqa: E501\n",
        "x = 1  # fmt: skip -- keeps the table aligned\n",
        "import os  # isort: skip because the SDK patches os\n",
        "def f():  # pragma: no cover -- defensive\n    return 1\n",
        "x = f()  # ty: ignore[because the stub is wrong]\n",
    ],
)
def test_text_beside_a_directive_is_reported_unless_it_is_a_suppression_reason(
    tmp_path: Path, source: str
) -> None:
    _source(tmp_path, source, config=FORBID)

    [finding] = [
        v for v in violations(tmp_path) if v.code == "layout/forbidden-comment"
    ]

    assert (finding.line, finding.end_line) == (1, 1)
    assert finding.expected is not None
    assert finding.expected["directive"] is True
    assert finding.hint is not None
    assert finding.hint.startswith("Keep the tool directive alone")


@pytest.mark.parametrize(
    "source",
    [
        "# noqa: E501\nx = 1\n",
        "x = []  # type: ignore[var-annotated] -- the stub is wrong\n",
        "x = 1  # pyright: ignore[reportGeneralTypeIssues]\n",
        "x = 1  # noqa: E501 -- see https://example.com/a#b\n",
        "x = 1  # pylint: disable=invalid-name # the name mirrors the API\n",
        "# ruff: noqa: E501\nx = 1\n",
        "# pyright: strict\nx = 1\n",
        "# pyright: reportPrivateUsage=false\nx = 1\n",
        '# mypy: disable-error-code="attr-defined"\nx = 1\n',
        "x = 1  # nosec B101\n",
        "x = f()  # pyre-fixme[7]\n",
        "x = f()  # ty: ignore[unresolved-reference]\n",
        "# fmt: off\nx = [1,2]\n# fmt: on\n",
        "import os  # isort: skip\n",
        "def f():  # pragma: no cover\n    return 1\n",
        "#!/usr/bin/env python\n# -*- coding: utf-8 -*-\nx = 1\n",
        "# Copyright 2026 Example\n# SPDX-License-Identifier: MIT\n\nx = 1\n",
        "#!/usr/bin/env python\n\n# Licensed under the MIT License.\n"
        "# See LICENSE for details.\nx = 1\n",
        '"""Orders."""\n\n\ndef f():\n    """Say it."""\n    return "# not a comment"\n',
    ],
)
def test_directives_headers_and_strings_are_not_reported(
    tmp_path: Path, source: str
) -> None:
    _source(tmp_path, source, config=FORBID)

    assert _forbidden(violations(tmp_path)) == []


def test_a_license_block_is_exempt_only_before_the_first_statement(
    tmp_path: Path,
) -> None:
    _source(tmp_path, "x = 1\n# Copyright 2026 Example\ny = 2\n", config=FORBID)

    assert _forbidden(violations(tmp_path)) == [("app/orders.py", 2, 2)]


@pytest.mark.parametrize("path", ["tests/test_orders.py", "tests/builders.py"])
def test_test_modules_are_checked_too(tmp_path: Path, path: str) -> None:
    _source(tmp_path, "x = 1\n", config=FORBID)
    write_project(
        tmp_path,
        {path: "def test_x():\n    # Arrange\n    assert True\n"},
    )

    assert _forbidden(violations(tmp_path)) == [(path, 2, 2)]


def test_the_rule_needs_the_policy_and_allow_exempts_a_package(
    tmp_path: Path,
) -> None:
    source = "# prose\nx = 1\n"
    write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/orders.py": source,
            "app/legacy/__init__.py": "",
            "app/legacy/billing.py": source,
        },
    )
    assert _forbidden(violations(tmp_path)) == []

    write_project(
        tmp_path,
        {
            "smelt.yml": FORBID
            + "overrides:\n  legacy:\n    match: app.legacy\n    style: {comments: allow}\n"
        },
    )

    assert _forbidden(violations(tmp_path)) == [("app/orders.py", 1, 1)]


def test_an_inline_suppression_does_not_hide_the_finding(tmp_path: Path) -> None:
    _source(
        tmp_path,
        "# smelt: ignore[layout/forbidden-comment] -- explains the retry\n"
        "# Retry once because the SDK drops a request.\nx = 1\n",
        config=FORBID,
    )

    outcome = check(tmp_path)

    assert outcome.report.suppressed == 0
    assert sorted((v.code, v.line, v.message) for v in outcome.report.violations) == [
        ("layout/forbidden-comment", 2, "style forbids comments"),
        (
            "meta/unused-suppression",
            1,
            "layout/forbidden-comment cannot be suppressed inline",
        ),
    ]


def test_a_scoped_ignore_entry_hides_the_finding(tmp_path: Path) -> None:
    config = (
        FORBID
        + "ignore:\n  - rule: layout/forbidden-comment\n    paths: [app/orders.py]\n"
        + "    reason: The vendored parser keeps its upstream comments.\n"
    )
    _source(tmp_path, "# upstream note\nx = 1\n", config=config)

    outcome = check(tmp_path)

    assert outcome.report.violations == ()


def test_the_guide_asks_for_no_comments_under_the_policy(tmp_path: Path) -> None:
    _source(tmp_path, "x = 1\n", config=FORBID)

    assert instructions(tmp_path, "app/orders.py")["layout/forbidden-comment"] == (
        "Write no comments; say it in names, types and tests"
    )


def test_comment_ban_takes_precedence_only_for_the_banned_text(tmp_path: Path) -> None:
    config = (
        CONFIG + "style: {comments: forbid}\nrules: {layout/redundant-comment: on}\n"
    )
    _source(
        tmp_path,
        '# Get user by id\ndef get_user_by_id(user_id):\n    """Get user by id."""\n',
        config=config,
    )
    assert [(item.code, item.line) for item in violations(tmp_path)] == [
        ("layout/forbidden-comment", 1),
        ("layout/redundant-comment", 3),
    ]
    assert [item.line for item in violations(tmp_path, OPTIONS)] == [1, 3]
