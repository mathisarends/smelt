from pathlib import Path

import pytest

from smelt.config import ConfigError, load_config
from tests.helpers import codes_at, violations, write_project

_RULE = "modeling/misplaced-discriminator"
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
_FIRST = _CONFIG + "style: {discriminator_position: first}\n"
_LAST = _CONFIG + "style: {discriminator_position: last}\n"
_IMPORTS = """\
from dataclasses import KW_ONLY, InitVar, dataclass, field
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field
"""
_STOPPED = """

@dataclass
class Stopped:
    kind: Literal["stopped"] = "stopped"

type Event = Started | Stopped
"""


def _project(tmp_path: Path, source: str, config: str = _FIRST) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/events.py": _IMPORTS + source,
        },
    )


def _started(body: str, decorator: str = "@dataclass") -> str:
    return f"\n{decorator}\nclass Started:\n{body}\n{_STOPPED}"


def test_a_member_with_its_discriminator_below_other_fields_is_reported(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        _started(
            "    sensor: str\n"
            '    kind: Literal["started"] = field(default="started", init=False)'
        ),
    )

    [finding] = violations(root)

    assert (finding.code, finding.path, finding.line) == (_RULE, "app/events.py", 9)
    assert finding.message == (
        'Started declares its discriminator "kind" as field 2 of 2, not first'
    )
    assert finding.expected == {
        "class": "Started",
        "field": "kind",
        "position": 2,
        "fields": 2,
        "discriminator_position": "first",
        "needs_constructor_change": False,
    }
    assert finding.hint is not None
    assert finding.hint.startswith(
        "Move kind above the other fields of Started. Field order is also"
    )


def test_a_default_that_would_precede_a_required_field_names_the_way_out(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        _started('    sensor: str\n    kind: Literal["started"] = "started"'),
    )

    [finding] = violations(root)

    assert finding.expected is not None
    assert finding.expected["needs_constructor_change"] is True
    assert finding.hint is not None
    assert (
        "A dataclass field with a default cannot precede a required field: declare "
        "it with field(default=..., init=False) or make the class keyword-only with "
        "kw_only=True."
    ) in finding.hint


@pytest.mark.parametrize(
    ("decorator", "body"),
    [
        pytest.param(
            "@dataclass(kw_only=True)",
            '    sensor: str\n    kind: Literal["started"] = "started"',
            id="keyword-only-class",
        ),
        pytest.param(
            "@dataclass",
            "    sensor: str\n"
            '    kind: Literal["started"] = field(default="started", kw_only=True)',
            id="keyword-only-field",
        ),
        pytest.param(
            "@dataclass",
            '    sensor: str = "door"\n    kind: Literal["started"] = "started"',
            id="no-required-field",
        ),
        pytest.param(
            "@dataclass",
            '    sensor: str\n    kind: Literal["started"]',
            id="required-discriminator",
        ),
    ],
)
def test_a_move_the_constructor_allows_needs_no_other_change(
    tmp_path: Path, decorator: str, body: str
) -> None:
    root = _project(tmp_path, _started(body, decorator))

    [finding] = violations(root)

    assert finding.expected is not None
    assert finding.expected["needs_constructor_change"] is False
    assert finding.hint is not None
    assert "dataclass" not in finding.hint


def test_a_required_discriminator_cannot_move_below_defaults(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        _started('    kind: Literal["started"]\n    sensor: str = "door"'),
        _LAST,
    )

    [finding] = violations(root)

    assert finding.message == (
        'Started declares its discriminator "kind" as field 1 of 2, not last'
    )
    assert finding.hint is not None
    assert finding.hint.startswith(
        "Move kind below the other fields of Started. A required dataclass field "
        "cannot follow a field with a default: give it a default or make the class "
        "keyword-only with kw_only=True."
    )


@pytest.mark.parametrize(
    ("source", "needs_constructor_change"),
    [
        pytest.param(
            "import attrs\n"
            + _started(
                "    sensor: str\n"
                '    kind: Literal["started"] = attrs.field(default="started")',
                "@attrs.define",
            ),
            True,
            id="attrs-class",
        ),
        pytest.param(
            "from typing import TypedDict\n\n"
            "class Started(TypedDict):\n"
            "    sensor: str\n"
            '    kind: Literal["started"]\n' + _STOPPED,
            False,
            id="typed-dict",
        ),
        pytest.param(
            "from typing import NamedTuple\n\n"
            "class Started(NamedTuple):\n"
            "    sensor: str\n"
            '    kind: Literal["started"] = "started"\n' + _STOPPED,
            False,
            id="named-tuple-whose-constructor-is-not-known",
        ),
    ],
)
def test_other_records_are_reported_with_what_is_known_of_their_constructor(
    tmp_path: Path, source: str, *, needs_constructor_change: bool
) -> None:
    root = _project(tmp_path, source)

    [finding] = violations(root)

    assert finding.message == (
        'Started declares its discriminator "kind" as field 2 of 2, not first'
    )
    assert finding.expected is not None
    assert finding.expected["needs_constructor_change"] is needs_constructor_change


@pytest.mark.parametrize(
    "body",
    [
        pytest.param('    kind: Literal["started"] = "started"', id="only-field"),
        pytest.param(
            '    kind: Literal["started"] = "started"\n    sensor: str = "door"',
            id="first-field",
        ),
        pytest.param(
            "    registry: ClassVar[dict[str, int]] = {}\n"
            "    seed: InitVar[int] = 0\n"
            "    _: KW_ONLY\n"
            '    kind: Literal["started"] = "started"\n'
            '    sensor: str = "door"',
            id="below-attributes-that-are-no-fields",
        ),
    ],
)
def test_a_discriminator_that_leads_the_fields_is_in_place(
    tmp_path: Path, body: str
) -> None:
    root = _project(tmp_path, _started(body))

    assert violations(root) == []


def test_a_model_counts_neither_its_configuration_nor_private_attributes(
    tmp_path: Path,
) -> None:
    source = """
class Ping(BaseModel):
    model_config: ConfigDict = ConfigDict(frozen=True)
    _seen: int = 0
    type: Literal["ping"] = "ping"
    payload: str

class Pong(BaseModel):
    payload: str
    type: Literal["pong"] = "pong"

class Envelope(BaseModel):
    message: Annotated[Ping | Pong, Field(discriminator="type")]
"""
    root = _project(tmp_path, source)

    assert codes_at(violations(root)) == [(_RULE, "app/events.py", 14)]
    write_project(root, {"smelt.yml": _LAST})
    assert codes_at(violations(root)) == [(_RULE, "app/events.py", 9)]


def test_a_member_that_inherits_the_declared_discriminator_is_left_alone(
    tmp_path: Path,
) -> None:
    source = """
class Message(BaseModel):
    type: str

class Ping(Message):
    payload: str
    sent: int

class Pong(Message):
    payload: str
    type: Literal["pong"] = "pong"

Reply = Annotated[Ping | Pong, Field(discriminator="type")]
"""
    root = _project(tmp_path, source)

    assert codes_at(violations(root)) == [(_RULE, "app/events.py", 15)]


def test_a_class_in_several_unions_is_reported_once(tmp_path: Path) -> None:
    source = _started('    sensor: str\n    kind: Literal["started"] = "started"') + (
        '\n@dataclass\nclass Paused:\n    kind: Literal["paused"] = "paused"\n\n'
        "type Lifecycle = Started | Paused\n"
    )
    root = _project(tmp_path, source)

    assert codes_at(violations(root)) == [(_RULE, "app/events.py", 9)]


def test_a_package_override_sets_the_other_end(tmp_path: Path) -> None:
    source = _started('    sensor: str\n    kind: Literal["started"] = "started"')
    root = _project(
        tmp_path,
        source,
        _FIRST
        + "overrides:\n  legacy:\n    match: app.legacy\n"
        + "    style: {discriminator_position: last}\n",
    )
    write_project(root, {"app/legacy/__init__.py": _IMPORTS + source})

    assert codes_at(violations(root)) == [(_RULE, "app/events.py", 9)]


def test_the_rule_is_off_until_a_position_is_configured(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        _started('    sensor: str\n    kind: Literal["started"] = "started"'),
        _CONFIG,
    )

    assert violations(root) == []


def test_a_position_is_first_or_last(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {"smelt.yml": _CONFIG + "style: {discriminator_position: middle}\n"},
    )

    with pytest.raises(ConfigError, match="discriminator_position"):
        load_config(root / "smelt.yml")
