from pathlib import Path

import pytest

from smelt.config import ConfigError, load_config
from tests.helpers import codes_at, violations, write_project

_RULE = "modeling/discriminator-name-convention"
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
_STYLE = _CONFIG + "style: {discriminator_name: type}\n"
_KINDS = """
    from enum import StrEnum

    class EventKind(StrEnum):
        STARTED = "started"
        STOPPED = "stopped"
    """
_MEMBERS = """
    from dataclasses import dataclass, field
    from typing import Literal

    from app.kinds import EventKind

    @dataclass(frozen=True, slots=True)
    class Started:
        sensor: str
        kind: Literal[EventKind.STARTED] = field(default=EventKind.STARTED, init=False)

    @dataclass(frozen=True, slots=True)
    class Stopped:
        kind: Literal[EventKind.STOPPED] = field(default=EventKind.STOPPED, init=False)
    """
_IMPORT = "from app.members import Started, Stopped\n"


def _events(tmp_path: Path, union: str, config: str = _STYLE) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/kinds.py": _KINDS,
            "app/members.py": _MEMBERS,
            "app/events.py": union,
        },
    )


def test_only_configured_union_fields_have_a_preferred_name(tmp_path: Path) -> None:
    source = """\
        from typing import Annotated as A, Union
        import pydantic as p
        from pydantic import Field as F
        Event = A[Start | Stop, F(discriminator="kind")]
        class Events(p.BaseModel):
            event: Union[Start, Stop] = p.Field(discriminator="type")
            other: str = F(discriminator="kind")
        Dynamic = A[Start | Stop, F(discriminator=choose)]
        Callable = A[Start | Stop, F(discriminator=choose())]
        Other = A[Start | Stop, unrelated.Field(discriminator="other")]
        """
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": source,
            "app/legacy/__init__.py": source,
            "app/shadow.py": "from typing import Annotated\nfrom pydantic import Field\nField = other\nX = Annotated[A | B, Field(discriminator='tag')]\n",
        },
    )
    assert violations(root) == []
    write_project(
        root,
        {
            "smelt.yml": _CONFIG
            + "style: {discriminator_name: type}\noverrides:\n  legacy:\n    match: app.legacy\n    style: {discriminator_name: kind}\n"
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        (_RULE, "app/__init__.py", 4),
        (_RULE, "app/legacy/__init__.py", 6),
    ]
    assert found[0].expected == {"actual": "kind", "discriminator_name": "type"}


@pytest.mark.parametrize("name", ["class", "not-a-field", ""])
def test_discriminator_names_must_be_python_identifiers(
    tmp_path: Path, name: str
) -> None:
    root = write_project(
        tmp_path, {"smelt.yml": _CONFIG + f"style: {{discriminator_name: '{name}'}}\n"}
    )
    with pytest.raises(
        ConfigError, match="discriminator_name must be a Python identifier"
    ):
        load_config(root / "smelt.yml")


def test_an_alias_of_classes_with_one_distinct_literal_field_is_reported_once(
    tmp_path: Path,
) -> None:
    root = _events(tmp_path, _IMPORT + "\ntype Event = Started | Stopped\n")

    [finding] = violations(root)

    assert (finding.code, finding.path, finding.line) == (_RULE, "app/events.py", 3)
    assert finding.message == (
        'union Event tells its members apart by "kind" instead of "type"'
    )
    assert finding.expected == {
        "actual": "kind",
        "discriminator_name": "type",
        "union": "Event",
        "members": [
            {"class": "Started", "path": "app/members.py", "line": 9},
            {"class": "Stopped", "path": "app/members.py", "line": 13},
        ],
    }
    assert finding.hint is not None
    assert "Rename kind to type in every member: Started, Stopped." in finding.hint


@pytest.mark.parametrize(
    "union",
    [
        pytest.param("Event = Started | Stopped", id="assignment"),
        pytest.param(
            "from typing import TypeAlias, Union\nEvent: TypeAlias = Union[Started, Stopped]",
            id="type-alias-of-typing-union",
        ),
        pytest.param(
            "from typing import Annotated\ntype Event = Annotated[Started | Stopped, 'events']",
            id="annotated",
        ),
        pytest.param('type Event = "Started | Stopped"', id="quoted-type-statement"),
        pytest.param(
            "import app.members as members\ntype Event = members.Started | members.Stopped",
            id="module-attribute",
        ),
        pytest.param(
            "type _Lifecycle = Started\ntype Event = _Lifecycle | Stopped",
            id="member-behind-an-alias",
        ),
    ],
)
def test_every_spelling_of_an_alias_names_the_same_union(
    tmp_path: Path, union: str
) -> None:
    root = _events(tmp_path, f"{_IMPORT}{union}\n")

    [finding] = violations(root)

    assert finding.expected is not None
    assert finding.expected["union"] == "Event"
    assert [member["class"] for member in finding.expected["members"]] == [
        "Started",
        "Stopped",
    ]


@pytest.mark.parametrize(
    "union",
    [
        pytest.param("type Event = Started | Stopped | None", id="none-member"),
        pytest.param("type Event = Started | Stopped | int", id="builtin-member"),
        pytest.param(
            "from decimal import Decimal\ntype Event = Started | Stopped | Decimal",
            id="class-outside-the-project",
        ),
        pytest.param('Event = "Started | Stopped"', id="plain-string"),
        pytest.param("type Event = Started", id="single-class"),
        pytest.param(
            "type Event = Started | Stopped\nStopped = Started", id="member-bound-twice"
        ),
        pytest.param(
            "def narrow(event: Started | Stopped) -> Started | Stopped:\n    return event",
            id="inline-annotation",
        ),
    ],
)
def test_a_union_with_an_undecided_member_is_left_alone(
    tmp_path: Path, union: str
) -> None:
    root = _events(tmp_path, f"{_IMPORT}{union}\n")

    assert violations(root) == []


@pytest.mark.parametrize(
    ("first", "second"),
    [
        pytest.param(
            'jsonrpc: Literal["2.0"] = "2.0"',
            'jsonrpc: Literal["2.0"] = "2.0"',
            id="same-value-in-both-members",
        ),
        pytest.param(
            'kind: Literal["a"] = "a"\n    op: Literal["x"] = "x"',
            'kind: Literal["b"] = "b"\n    op: Literal["y"] = "y"',
            id="two-qualifying-fields",
        ),
        pytest.param(
            'kind: Literal["a", "b"] = "a"',
            'kind: Literal["c"] = "c"',
            id="several-values",
        ),
        pytest.param(
            "kind: Literal[1] = 1", "kind: Literal[2] = 2", id="number-values"
        ),
        pytest.param(
            'kind: Literal["started"] = "started"',
            "kind: Literal[EventKind.STOPPED] = EventKind.STOPPED",
            id="string-and-enum-member",
        ),
        pytest.param(
            'kind: Literal["a"] = "a"',
            'state: Literal["b"] = "b"',
            id="no-common-field",
        ),
        pytest.param(
            'kind: Literal["a"] = "a"\n    kind: Literal["c"] = "c"',
            'kind: Literal["b"] = "b"',
            id="field-declared-twice",
        ),
        pytest.param(
            'type: Literal["a"] = "a"',
            'type: Literal["b"] = "b"',
            id="configured-name",
        ),
    ],
)
def test_fields_that_do_not_decide_the_discriminator_are_left_alone(
    tmp_path: Path, first: str, second: str
) -> None:
    root = _events(
        tmp_path,
        "from typing import Literal\n"
        "from pydantic import BaseModel\n"
        "from app.kinds import EventKind\n\n"
        f"class First(BaseModel):\n    {first}\n\n"
        f"class Second(BaseModel):\n    {second}\n\n"
        "type Event = First | Second\n",
    )

    assert violations(root) == []


def test_a_protocol_constant_beside_the_discriminator_does_not_hide_it(
    tmp_path: Path,
) -> None:
    root = _events(
        tmp_path,
        """
        from typing import Literal, TypedDict

        class Request(TypedDict):
            jsonrpc: Literal["2.0"]
            op: Literal["request"]

        class Response(TypedDict):
            jsonrpc: Literal["2.0"]
            op: Literal["response"]

        type Message = Request | Response
        """,
    )

    [finding] = violations(root)

    assert finding.expected is not None
    assert finding.expected["actual"] == "op"


def test_a_field_inherited_from_a_base_class_does_not_count(tmp_path: Path) -> None:
    root = _events(
        tmp_path,
        """
        from typing import Literal

        class Shared:
            kind: Literal["shared"] = "shared"

        class First(Shared):
            pass

        class Second(Shared):
            kind: Literal["second"] = "second"

        type Event = First | Second
        """,
    )

    assert violations(root) == []


def test_enum_members_are_compared_by_where_they_are_defined(tmp_path: Path) -> None:
    root = _events(
        tmp_path,
        """
        from typing import Literal

        import app.kinds
        from app.kinds import EventKind

        class First:
            kind: Literal[EventKind.STARTED] = EventKind.STARTED

        class Second:
            kind: Literal[app.kinds.EventKind.STARTED] = EventKind.STARTED

        type Event = First | Second
        """,
    )

    assert violations(root) == []


def test_an_alias_that_repeats_a_declared_union_is_covered_by_it(
    tmp_path: Path,
) -> None:
    root = _events(
        tmp_path,
        """
        from typing import Annotated, Literal

        from pydantic import BaseModel, Field

        class Ping(BaseModel):
            op: Literal["ping"] = "ping"

        class Pong(BaseModel):
            op: Literal["pong"] = "pong"

        class Close(BaseModel):
            op: Literal["close"] = "close"

        type Heartbeat = Ping | Pong
        type Message = Annotated[Ping | Pong | Close, Field(discriminator="op")]
        """,
    )

    found = violations(root)

    assert codes_at(found) == [(_RULE, "app/events.py", 15)]
    assert found[0].expected == {"actual": "op", "discriminator_name": "type"}


def test_only_the_largest_of_nested_aliases_is_reported(tmp_path: Path) -> None:
    root = _events(
        tmp_path,
        """
        from typing import Literal

        class Ping:
            op: Literal["ping"] = "ping"

        class Pong:
            op: Literal["pong"] = "pong"

        class Close:
            op: Literal["close"] = "close"

        type Heartbeat = Ping | Pong
        type Message = Heartbeat | Close
        type Frame = Close | Heartbeat
        """,
    )

    [finding] = violations(root)

    assert finding.expected is not None
    assert finding.expected["union"] == "Message"
    assert [member["class"] for member in finding.expected["members"]] == [
        "Ping",
        "Pong",
        "Close",
    ]


def test_a_package_override_names_the_field_of_its_unions(tmp_path: Path) -> None:
    union = _IMPORT + "\ntype Event = Started | Stopped\n"
    root = _events(
        tmp_path,
        union,
        _STYLE
        + "overrides:\n  legacy:\n    match: app.legacy\n"
        + "    style: {discriminator_name: kind}\n",
    )
    write_project(root, {"app/legacy/__init__.py": union})

    assert codes_at(violations(root)) == [(_RULE, "app/events.py", 3)]
