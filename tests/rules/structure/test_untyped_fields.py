from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "typing/untyped-dict-field"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"


def _project(root: Path, source: str) -> Path:
    return write_project(
        root,
        {"smelt.yml": _CONFIG, "app/__init__.py": "", "app/records.py": source},
    )


def test_a_record_reports_the_field_and_its_annotation(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        from dataclasses import dataclass
        from typing import Any

        type Payload = dict[str, Any]

        @dataclass(frozen=True)
        class Customer:
            name: str
            address: dict[str, Any] | None
            history: tuple[Payload, ...] = ()
        """,
    )

    found = violations(root, _SELECTED)

    assert [(v.line, v.column, v.message) for v in found] == [
        (
            9,
            14,
            "Customer.address holds dict[str, Any] | None, which names no fields",
        ),
        (
            10,
            14,
            "Customer.history holds tuple[Payload, ...], "
            "an alias of a dictionary that names no fields",
        ),
    ]
    assert found[0].expected == {
        "class": "Customer",
        "field": "address",
        "annotation": "dict[str, Any] | None",
        "alias": False,
        "automatic_rewrite": False,
    }


@pytest.mark.parametrize(
    "header",
    [
        "@dataclass\nclass Record:",
        "@dataclass(frozen=True, slots=True)\nclass Record(Plain):",
        "@attrs.define\nclass Record:",
        "class Record(BaseModel):",
        "class Record(Shared):",
        "class Record(NamedTuple):",
        "class Record(TypedDict, total=False):",
        "class Record(msgspec.Struct):",
    ],
)
def test_every_kind_of_record_is_read(tmp_path: Path, header: str) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/base.py": """\
                from pydantic import BaseModel

                class Plain: ...
                class Shared(BaseModel): ...
                """,
            "app/records.py": "import attrs, msgspec\n"
            "from dataclasses import dataclass\n"
            "from typing import Any, NamedTuple, TypedDict\n"
            "from pydantic import BaseModel\n"
            "from app.base import Plain, Shared\n"
            f"{header}\n    data: dict[str, Any]\n",
        },
    )

    found = violations(root, _SELECTED)

    assert [v.message for v in found] == [
        "Record.data holds dict[str, Any], which names no fields"
    ]


def test_typed_content_and_attributes_that_are_no_fields_stay_quiet(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        from collections.abc import Callable
        from dataclasses import InitVar, dataclass
        from typing import Any, ClassVar

        from library import Remote
        from pydantic import BaseModel, JsonValue

        @dataclass
        class Call:
            registry: ClassVar[dict[str, Any]] = {}
            raw: InitVar[dict[str, Any]]
            arguments: dict[str, JsonValue]
            counts: dict[str, int]
            handlers: dict[type[Any], object]
            parse: Callable[[dict[str, Any]], None]

        class Model(BaseModel):
            __pydantic_extra__: dict[str, Any]
            _cache: dict[str, Any] = {}

        class Undecorated(Call):
            state: dict[str, Any]

        class Service:
            pending: dict[str, Any]

            def __init__(self) -> None:
                self.cache: dict[str, Any] = {}

        class Mirrored(Remote):
            data: dict[str, Any]

        def run() -> None:
            local: dict[str, Any] = {}
        """,
    )

    assert violations(root, _SELECTED) == []


def test_a_package_can_enable_the_rule_on_its_own(tmp_path: Path) -> None:
    source = """\
        from typing import Any, NamedTuple

        class Entry(NamedTuple):
            data: dict[str, Any]
        """
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG
            + f"overrides:\n  reports: {{match: app.reports, rules: {{{_RULE}: on}}}}\n",
            "app/__init__.py": "",
            "app/reports/__init__.py": source,
            "app/wire/__init__.py": source,
        },
    )

    assert codes_at(violations(root)) == [(_RULE, "app/reports/__init__.py", 4)]


def test_open_type_alias_covers_only_its_own_fields(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        from collections.abc import Mapping
        from dataclasses import dataclass
        from typing_extensions import TypeAlias as Alias
        # smelt: open-mapping -- Handlers choose their own parameter names
        Arguments: Alias = "Mapping[str, object]"
        type Calls = tuple[Arguments, ...]

        @dataclass
        class Job:
            inputs: Calls
            output: Arguments | None
            raw: Mapping[str, object]
        """,
    )
    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/records.py", 12)]


def test_field_rule_alone_checks_declarations_in_its_scope(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        # smelt: open-mapping -- old contract
        type Counts = dict[str, int]
        """,
    )
    assert violations(root) == []
    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/records.py", 1)]


def test_only_untyped_values_inside_annotations_and_unions_count(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        from typing import Annotated, Any, Literal, Optional, TypedDict, Union

        class Event(TypedDict):
            raw: dict[str, Optional[Any]]
            other: dict[str, Union[object, None]]
            quoted: dict[str, "Any"]
            metadata: dict[str, Annotated[Any, "tag"]]
            named: dict[str, Annotated[int, "Any"]]
            literal: dict[str, Literal["Any"]]
            nested: dict[str, list[Any]]
            scalar: dict[str, Optional[int]]
        """,
    )
    assert [v.line for v in violations(root, _SELECTED)] == [4, 5, 6, 7]
