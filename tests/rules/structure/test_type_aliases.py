from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.diagnostics.fixes import Applicability
from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

_RULE = "typing/prefer-type-statement"
_SELECTED = CheckOptions(select=(_RULE,))


def _project(root: Path, source: str, *, requires: str = ">=3.12") -> Path:
    return write_project(
        root,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "pyproject.toml": f'[project]\nrequires-python = "{requires}"\n',
            "app/__init__.py": "",
            "app/schema.py": source,
        },
    )


@pytest.mark.parametrize(
    ("imports", "value", "form"),
    [
        ("from typing import Annotated", "Annotated[int, 'px']", "Annotated"),
        ("from typing import Literal", "Literal['a', 'b']", "Literal"),
        ("from typing import Optional", "Optional[int]", "Optional"),
        ("from typing import Union", "Union[int, str]", "Union"),
        ("from typing import Callable", "Callable[[int], str]", "Callable"),
        ("from collections.abc import Callable", "Callable[[int], str]", "Callable"),
        ("import collections.abc", "collections.abc.Callable[[int], str]", "Callable"),
        ("import typing as t", "t.Literal['a']", "Literal"),
        ("from typing_extensions import Literal as L", "L['a']", "Literal"),
        ("from typing import Literal", "Other | Literal['c']", "Union"),
        ("from typing import Literal", "int | str | Literal['c']", "Union"),
        ("import decimal", "decimal.Decimal | None", "Union"),
    ],
)
def test_an_assigned_type_is_reported(
    tmp_path: Path, imports: str, value: str, form: str
) -> None:
    root = _project(tmp_path, f"{imports}\n\nAlias = {value}\n")

    assert violations(root) == []
    [finding] = violations(root, _SELECTED)

    assert codes_at([finding]) == [(_RULE, "app/schema.py", 3)]
    assert finding.expected is not None
    assert (finding.expected["alias"], finding.expected["form"]) == ("Alias", form)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("type Alias = Literal['a']", id="type-statement"),
        pytest.param("Alias: TypeAlias = Literal['a']", id="left-to-ruff"),
        pytest.param("Alias = list[int]", id="plain-generic"),
        pytest.param("Alias = READ | WRITE", id="flags"),
        pytest.param("Alias = other['a']", id="lookup"),
        pytest.param("Alias = Literal", id="bare-form"),
        pytest.param("Alias = Literal['a']\nAlias = Literal['b']", id="rebound"),
        pytest.param("if FLAG:\n    Alias = Literal['a']", id="conditional"),
        pytest.param("class Box:\n    Alias = Literal['a']", id="class-attribute"),
        pytest.param("def f():\n    Alias = Literal['a']", id="local"),
        pytest.param("class Literal: ...\nAlias = Literal['a']", id="shadowed"),
    ],
)
def test_other_statements_stay_quiet(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, f"from typing import Literal, TypeAlias\n\n{source}\n")

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "use",
    [
        "isinstance(value, Alias)",
        "issubclass(value, (int, Alias))",
        "get_args(Alias)",
        "typing.get_origin(Alias)",
        "Alias.__args__",
        "Alias(value)",
    ],
)
def test_an_alias_used_at_run_time_stays_quiet(tmp_path: Path, use: str) -> None:
    root = _project(
        tmp_path,
        "import typing\n"
        "from typing import Union, get_args\n\n"
        "Alias = Union[int, str]\n\n"
        f"def read(value):\n    return {use}\n",
    )

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize("argument", ["Variants", "variants=Variants"])
def test_metadata_helper_receives_the_union_it_inspects(
    tmp_path: Path, argument: str
) -> None:
    root = _project(
        tmp_path,
        "from typing import Annotated, Literal\n"
        "from .tags import discriminator\n\n"
        "Variants = Literal['light'] | Literal['room']\n"
        f"Event = Annotated[Variants, discriminator({argument})]\n",
    )
    (root / "app/tags.py").write_text(
        "from typing import get_args\n\n"
        "def discriminator(variants):\n    return get_args(variants)\n",
        encoding="utf-8",
    )

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/schema.py", 5)]


def test_cast_uses_the_alias_as_a_type(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from typing import Literal, cast as narrow\n\n"
        "Mode = Literal['on', 'off']\n"
        "def parse(value):\n    return narrow(Mode, value)\n",
    )

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/schema.py", 3)]


@pytest.mark.parametrize(
    "metadata",
    [
        "Field(alias='x')",
        "Field(default=3, ge=0)",
        "Field(3)",
        "Field(**options)",
        "pydantic.Field(validation_alias='x')",
        "typer.Option('--size')",
    ],
)
def test_metadata_that_a_type_statement_would_lose_stays_quiet(
    tmp_path: Path, metadata: str
) -> None:
    root = _project(tmp_path, _annotated(metadata))

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "metadata",
    [
        "Field(ge=0, le=10)",
        "Field(..., max_length=80)",
        "Field(discriminator='kind')",
        "Depends(current_user)",
        "Header(alias='x-token')",
    ],
)
def test_metadata_that_works_in_a_type_statement_is_reported(
    tmp_path: Path, metadata: str
) -> None:
    root = _project(tmp_path, _annotated(metadata))

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/schema.py", 8)]


def _annotated(metadata: str) -> str:
    return (
        "from typing import Annotated\n\n"
        "import pydantic\n"
        "import typer\n"
        "from fastapi import Depends, Header\n"
        "from pydantic import Field\n\n"
        f"Alias = Annotated[int, {metadata}]\n"
    )


@pytest.mark.parametrize(
    "source",
    [
        "T = TypeVar('T')\nAlias = Callable[[T], None]\n",
        "P = ParamSpec('P')\nAlias = Callable[P, None]\n",
        "Alias = Callable[[AnyStr], None]\n",
    ],
)
def test_a_generic_alias_stays_quiet(tmp_path: Path, source: str) -> None:
    root = _project(
        tmp_path,
        "from typing import AnyStr, Callable, ParamSpec, TypeVar\n\n" + source,
    )

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize("requires", [">=3.11", ""])
def test_older_and_unknown_targets_stay_quiet(tmp_path: Path, requires: str) -> None:
    root = _project(
        tmp_path,
        "from typing import Literal\n\nAlias = Literal['a']\n",
        requires=requires,
    )

    assert violations(root, _SELECTED) == []


def test_an_inline_exception_keeps_an_assignment(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from typing import Literal\n\n"
        f"Alias = Literal['a']  # smelt: ignore[{_RULE}] -- read by a CLI library\n",
    )

    assert violations(root, _SELECTED) == []


def test_repair_keeps_assignment_when_published_schema_would_change(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        from typing import Annotated
        from pydantic import BaseModel, Field

        _Id = Annotated[str, Field(min_length=1)]

        class Lamp(BaseModel):
            id: _Id
        """,
    )
    [finding] = violations(root, _SELECTED)
    assert finding.hint is not None
    assert "$defs" in finding.hint
    assert "keep the assignment" in finding.hint
    assert "$ref" in finding.hint
    assert finding.fix is not None
    assert finding.fix.applicability is Applicability.DISPLAY


def test_a_non_pydantic_field_does_not_change_fix_applicability(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        "from typing import Annotated\nfrom other import Field\nAlias = Annotated[int, Field(gt=0)]\n",
    )
    [finding] = violations(root, _SELECTED)
    assert finding.fix is not None
    assert finding.fix.applicability is Applicability.UNSAFE
