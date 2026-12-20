from __future__ import annotations

from textwrap import dedent
from typing import TYPE_CHECKING

import pytest

from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.diagnostics.violation import Violation

POLICY = """
    version: 4
    project: {root_packages: [app]}
    rules: {tests/bundled-exception-cases: hint}
    """
HEADER = """\
import datetime
from datetime import date

import pytest
from pytest import raises

from app.config import Settings, load, registry

"""


def _review(root: Path, source: str, *, policy: str = POLICY) -> list[Violation]:
    write_project(
        root,
        {
            "smelt.yml": policy,
            "app/__init__.py": "",
            "app/config.py": """
                class Settings:
                    @classmethod
                    def parse(cls, text): ...


                class Registry: ...


                registry = Registry()


                def load(path): ...
                """,
            "tests/test_config.py": HEADER + dedent(source).lstrip("\n"),
        },
    )
    return violations(root)


MONTH_BOUNDS = """
    def test_month_bounds():
        with pytest.raises(ValueError, match="month"):
            date(2024, 0, 1)
        with pytest.raises(ValueError, match="month"):
            date(2024, 13, 1)
    """


def test_one_operation_is_reported_once_with_its_blocks(tmp_path: Path) -> None:
    [finding] = _review(tmp_path, MONTH_BOUNDS)

    assert finding.code == "tests/bundled-exception-cases"
    assert finding.severity.value == "hint"
    assert finding.line == 9
    assert finding.expected == {
        "test": "test_month_bounds",
        "cases": 2,
        "targets": ["datetime.date"],
        "blocks": [
            {"line": 10, "target": "datetime.date"},
            {"line": 12, "target": "datetime.date"},
        ],
    }
    assert finding.hint is not None
    assert finding.hint.startswith("Parametrize the input")


def test_different_operations_ask_for_one_test_each(tmp_path: Path) -> None:
    [finding] = _review(
        tmp_path,
        '''
        class TestConfig:
            async def test_rejections(self):
                """Every entry point validates its input."""
                with raises(ValueError):
                    Settings(retries=-1)
                with raises(TypeError, match="text"):
                    Settings.parse(42)
                with raises((OSError, ValueError)):
                    await load(f"{'missing'}.yml")
                with raises(ValueError):
                    datetime.date(2024, 0, 1)
        ''',
    )

    assert finding.expected is not None
    assert finding.expected["test"] == "TestConfig.test_rejections"
    assert finding.expected["cases"] == 4
    assert finding.expected["targets"] == [
        "app.config.Settings",
        "app.config.Settings.parse",
        "app.config.load",
        "datetime.date",
    ]
    assert finding.hint is not None
    assert finding.hint.startswith("Write one test per operation")


def test_parametrized_values_and_fresh_objects_are_separate_inputs(
    tmp_path: Path,
) -> None:
    [finding] = _review(
        tmp_path,
        """
        def make(**options):
            return Settings(**options)


        @pytest.mark.parametrize("retries", [-1, None])
        def test_rejects_retries(retries):
            with pytest.raises(ValueError):
                make(retries=retries)
            with pytest.raises(ValueError):
                load([Settings(), {"retries": retries}])
        """,
    )

    assert finding.expected is not None
    assert finding.expected["targets"] == ["app.config.load", "tests.test_config.make"]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """
            @pytest.mark.parametrize(
                "month",
                [
                    pytest.param(0, id="below-minimum"),
                    pytest.param(13, id="above-maximum"),
                ],
            )
            def test_date_rejects_month_outside_calendar_range(month):
                with pytest.raises(ValueError, match="month"):
                    date(2024, month, 1)
            """,
            id="parametrized",
        ),
        pytest.param(
            """
            def test_rejects_month_zero():
                with pytest.raises(ValueError, match="month"):
                    date(2024, 0, 1)


            def test_rejects_month_thirteen():
                with pytest.raises(ValueError, match="month"):
                    date(2024, 13, 1)
            """,
            id="separate-tests",
        ),
    ],
)
def test_both_repairs_are_quiet(tmp_path: Path, source: str) -> None:
    assert _review(tmp_path, source) == []


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            """
            queue.close()
            with pytest.raises(ValueError):
                queue.put(1)
            with pytest.raises(ValueError):
                queue.put(2)
            assert queue.empty()
            """,
            id="lifecycle",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError):
                queue.put(1)
            with pytest.raises(ValueError):
                queue.put(2)
            """,
            id="fixture-receiver",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError):
                registry.add("a b")
            with pytest.raises(ValueError):
                registry.add("")
            """,
            id="imported-object-receiver",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError):
                queue("a")
            with pytest.raises(ValueError):
                queue("b")
            """,
            id="called-fixture",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError):
                load(queue)
            with pytest.raises(ValueError):
                Settings(queue)
            """,
            id="shared-fixture-argument",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError):
                load("a.yml")
            with pytest.raises(ValueError):
                load("a.yml")
            """,
            id="repeated-action",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError) as error:
                load("a.yml")
            with pytest.raises(ValueError):
                load("b.yml")
            """,
            id="captured-exception",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError):
                load("a.yml")
            with pytest.raises(ValueError):
                load("b.yml")
            assert Settings()
            """,
            id="later-check",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError):
                load("a.yml")
                load("b.yml")
            with pytest.raises(ValueError):
                load("c.yml")
            """,
            id="two-calls-in-a-block",
        ),
        pytest.param(
            """
            with pytest.raises(ValueError), pytest.warns(UserWarning):
                load("a.yml")
            with pytest.raises(ValueError), pytest.warns(UserWarning):
                load("b.yml")
            """,
            id="second-context-manager",
        ),
        pytest.param(
            """
            with pytest.raises(TypeError):
                class Empty(Settings): ...
            with pytest.raises(TypeError):
                class Other(Settings): ...
            """,
            id="class-definitions",
        ),
        pytest.param(
            """
            def check():
                with pytest.raises(ValueError):
                    load("a.yml")
                with pytest.raises(ValueError):
                    load("b.yml")

            check()
            """,
            id="nested-function",
        ),
        pytest.param(
            """
            for path in ("a.yml", "b.yml"):
                with pytest.raises(ValueError):
                    load(path)
            """,
            id="loop",
        ),
        pytest.param(
            """
            with pytest.warns(UserWarning):
                load("a.yml")
            with pytest.warns(UserWarning):
                load("b.yml")
            """,
            id="warnings",
        ),
    ],
)
def test_sequences_that_may_depend_on_each_other_are_quiet(
    tmp_path: Path, body: str
) -> None:
    source = "def test_rejections(queue):\n" + dedent(body).lstrip("\n").replace(
        "\n", "\n    "
    ).join(["    ", ""])

    assert _review(tmp_path, source) == []


@pytest.mark.parametrize(
    "shadow",
    [
        pytest.param("def raises(*errors, **options): ...", id="raises"),
        pytest.param("date = registry.factory()", id="call-target"),
    ],
)
def test_shadowed_names_are_not_resolved(tmp_path: Path, shadow: str) -> None:
    source = dedent(MONTH_BOUNDS).replace("pytest.raises", "raises")

    assert len(_review(tmp_path, source)) == 1
    assert _review(tmp_path, f"{shadow}\n\n{source}") == []


@pytest.mark.parametrize(
    "policy",
    [
        pytest.param("version: 4\nproject: {root_packages: [app]}\n", id="not-enabled"),
        pytest.param(POLICY.replace("hint", "off"), id="off"),
        pytest.param(
            dedent(POLICY) + "tests: {quality_exclude: ['tests/**']}\n",
            id="excluded-path",
        ),
    ],
)
def test_the_hint_needs_its_own_selection(tmp_path: Path, policy: str) -> None:
    assert _review(tmp_path, MONTH_BOUNDS, policy=policy) == []
