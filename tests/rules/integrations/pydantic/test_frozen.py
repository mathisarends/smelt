from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "pydantic/mutable-field-in-frozen-model"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 4\nproject: {root_packages: [app]}\n"


def test_only_frozen_model_instance_collections_are_reported(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
            from pydantic import BaseModel as Model, ConfigDict as Config, Field
            from typing import ClassVar, Mapping
            class Snapshot(Model):
                model_config = Config(frozen=True)
                values: list[str] = Field(default_factory=list)
                cache: ClassVar[dict] = {}
                _private: set
                items: tuple
                flags: frozenset
                info: Mapping[str,int]
            class Distribution(Snapshot):
                weights: dict[str, int]
                names: set[str] = set()
            class Mutable(Distribution):
                model_config = Config(frozen=False)
                edits: list
            class Plain(Model):
                values: list
            class Unknown(Snapshot):
                model_config = Config(**options)
                items: list
            class Mixed(Snapshot, Other):
                tags: set
            """,
            "app/shadow.py": """\
            import pydantic as p
            list = Other
            class Frozen(p.BaseModel):
                model_config = p.ConfigDict(frozen=True)
                entries: list
            """,
        },
    )
    assert violations(root) == []
    assert codes_at(violations(root, _SELECTED)) == [
        (_RULE, "app/__init__.py", 5),
        (_RULE, "app/__init__.py", 12),
        (_RULE, "app/__init__.py", 13),
    ]


def test_union_reports_only_the_first_mutable_member_per_field(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
            import typing as t
            from collections.abc import Mapping
            from pydantic import BaseModel, ConfigDict
            from custom import Optional

            class Model(BaseModel):
                model_config = ConfigDict(frozen=True)
                items: list[str] | None = None
                tags: t.Optional[set[str]] = None
                meta: t.Union[dict[str, int], None] = None
                raw: str | dict[str, int]
                choices: t.Union[str, list[str] | set[str], dict]
                stable: tuple[int, ...] | None
                view: t.Optional[Mapping[str, int]]
                wrapped: t.Union[str, tuple[list[str], ...]]
                custom: Optional[list[str]]
                cache: t.ClassVar[list | None]
            """,
        },
    )

    assert [
        (item.expected["field"], item.expected["mutable_type"])
        for item in violations(root, _SELECTED)
        if item.expected
    ] == [
        ("items", "builtins.list"),
        ("tags", "builtins.set"),
        ("meta", "builtins.dict"),
        ("raw", "builtins.dict"),
        ("choices", "builtins.list"),
    ]


def test_frozen_base_reaches_fields_through_facades_and_imports(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "from .base import Config as PublicConfig\n",
            "app/base.py": """\
            from pydantic import BaseModel, ConfigDict
            class Config(BaseModel):
                model_config = ConfigDict(frozen=True)
                inherited: set[int]
            class LocalConfig(Config):
                env: dict[str, str]
            """,
            "app/sandbox.py": """\
            from app.base import Config
            class SandboxConfig(Config):
                env: dict[str, str]
            """,
            "app/shell.py": """\
            from app import PublicConfig as Base
            from typing import Annotated as A
            from pydantic import Field
            class Command(Base):
                argv: A[list[str], Field(min_length=1)]
                data: A[dict[str, int] | None, Field()]
                meta: A[str, list[str]]
                wrapped: tuple[A[list[str], Field()], ...]
            """,
            "app/tools.py": """\
            from . import shell
            class Tool(shell.Command):
                flags: set[str]
            """,
        },
    )

    assert codes_at(violations(root, _SELECTED)) == [
        (_RULE, "app/base.py", 4),
        (_RULE, "app/base.py", 6),
        (_RULE, "app/sandbox.py", 3),
        (_RULE, "app/shell.py", 5),
        (_RULE, "app/shell.py", 6),
        (_RULE, "app/tools.py", 3),
    ]
    only_tool = CheckOptions(select=(_RULE,), paths=("app/tools.py",))
    assert codes_at(violations(root, only_tool)) == [(_RULE, "app/tools.py", 3)]


def test_unfreezing_and_unknown_bases_stop_inherited_findings(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/base.py": """\
            from pydantic import BaseModel, ConfigDict
            class Config(BaseModel):
                model_config = ConfigDict(frozen=True)
            """,
            "app/middle.py": """\
            from app.base import Config
            from pydantic import ConfigDict
            class Mutable(Config):
                model_config = ConfigDict(frozen=False)
                values: list[str]
            class Dynamic(Config):
                model_config = ConfigDict(**options)
            class Mixed(Config, Other):
                values: dict
            """,
            "app/legacy.py": """\
            from app.base import Config as Base
            class Legacy(Base):
                class Config:
                    frozen = False
                values: list[str]
            """,
            "app/child.py": """\
            from app.middle import Mutable, Dynamic, Mixed
            from external import Config
            from pydantic import ConfigDict
            class Child(Mutable):
                values: list[str]
            class Unknown(Dynamic):
                values: list[str]
            class Ambiguous(Mixed):
                values: list[str]
            class External(Config):
                model_config = ConfigDict(frozen=True)
                values: list[str]
            class FrozenAgain(Mutable):
                model_config = ConfigDict(frozen=True)
                values: list[str]
            """,
        },
    )

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/child.py", 15)]


def test_ambiguous_reexports_and_cycles_are_unknown(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "from vendor import Config\nfrom .base import Config\n",
            "app/base.py": """\
            from pydantic import BaseModel, ConfigDict
            class Config(BaseModel):
                model_config = ConfigDict(frozen=True)
            """,
            "app/model.py": """\
            from app import Config
            from app.other import Other
            class Unknown(Config):
                data: dict
            class Cyclic(Other):
                data: dict
            """,
            "app/other.py": """\
            from app.model import Cyclic
            class Other(Cyclic):
                data: dict
            """,
        },
    )

    assert violations(root, _SELECTED) == []


def test_dict_advice_is_mapping_and_mapping_fields_are_quiet(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
            from collections.abc import Mapping
            from typing import Annotated
            from pydantic import BaseModel, ConfigDict, Field, JsonValue
            class Snapshot(BaseModel):
                model_config = ConfigDict(frozen=True)
                labels: dict[str, str]
                payload: Annotated[dict[str, JsonValue], Field(min_length=1)]
                items: list[str]
                tags: set[str]
                view: Mapping[str, str]
                sources: Annotated[Mapping[str, JsonValue], Field(min_length=1)]
            """,
        },
    )

    mapping = (
        "Review ownership and serialization. Consider Mapping[K, V]: Pydantic copies "
        "the input and a type checker rejects writes, but the value stays a dict at "
        "run time."
    )
    assert [
        (item.expected["field"], item.hint)
        for item in violations(root, _SELECTED)
        if item.expected
    ] == [
        ("labels", mapping),
        ("payload", mapping),
        ("items", "Review ownership and serialization. Consider tuple."),
        ("tags", "Review ownership and serialization. Consider frozenset."),
    ]


_MODELS = """\
from pydantic import BaseModel, ConfigDict
class Event(BaseModel):
    model_config = ConfigDict(frozen=True)
class Loose(BaseModel):
    model_config = ConfigDict(frozen=False)
class Details(BaseModel):
    languages: list[str] | None = None
class Mixin:
    tags: set[str] = set()
class Child(Event):
    pass
class Thawed(Event):
    model_config = ConfigDict(frozen=False)
class Dynamic(BaseModel):
    model_config = ConfigDict(**options)
class Configured:
    model_config = ConfigDict(frozen=True)
"""


@pytest.mark.parametrize(
    ("bases", "frozen"),
    [
        ("Details, Event", True),
        ("Event, Details", True),
        ("Loose, Event", True),
        ("Event, Loose", False),
        ("Event, BaseModel", True),
        ("Thawed, Child", True),
        ("Child, Thawed", False),
        ("Mixin, Event", True),
        ("Event, External", False),
        ("Event, Dynamic", False),
        ("Event, Configured", False),
        ("Event, Generic[T]", False),
        ("Event, Missing", False),
    ],
)
def test_the_last_base_that_sets_frozen_decides(
    tmp_path: Path, bases: str, *, frozen: bool
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/models.py": _MODELS,
            "app/turn.py": (
                "from typing import Generic\n"
                "from pydantic import BaseModel\n"
                "from vendor import External\n"
                "from app.models import (\n"
                "    Child, Configured, Details, Dynamic, Event, Loose, Mixin, Thawed\n"
                ")\n"
                f"class Turn({bases}):\n"
                "    parts: list[str]\n"
            ),
        },
    )

    only_turn = CheckOptions(select=(_RULE,), paths=("app/turn.py",))
    expected = [(_RULE, "app/turn.py", 8)] if frozen else []
    assert codes_at(violations(root, only_turn)) == expected


def test_field_of_an_unfrozen_mixin_is_reported_once_where_declared(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/models.py": _MODELS,
            "app/turn.py": """\
            from app.models import Details, Event, Mixin
            class TurnEnd(Details, Event):
                pass
            class TurnStart(Event, Details):
                pass
            class LastTurn(TurnEnd):
                pass
            class Tagged(Mixin, Event):
                pass
            """,
        },
    )

    found = violations(root, _SELECTED)

    assert codes_at(found) == [
        (_RULE, "app/models.py", 7),
        (_RULE, "app/models.py", 9),
    ]
    assert [(item.message, item.expected) for item in found] == [
        (
            "Frozen model TurnEnd inherits Details.languages with mutable list contents",
            {
                "class": "TurnEnd",
                "field": "languages",
                "mutable_type": "builtins.list",
                "declared_by": "Details",
            },
        ),
        (
            "Frozen model Tagged inherits Mixin.tags with mutable set contents",
            {
                "class": "Tagged",
                "field": "tags",
                "mutable_type": "builtins.set",
                "declared_by": "Mixin",
            },
        ),
    ]


def test_field_of_a_frozen_base_is_not_reported_again(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
            from pydantic import BaseModel, ConfigDict
            class Event(BaseModel):
                model_config = ConfigDict(frozen=True)
                parts: list[str]
            class Plain(BaseModel):
                pass
            class Turn(Plain, Event):
                pass
            class Diamond(Turn, Event):
                pass
            """,
        },
    )

    [finding] = violations(root, _SELECTED)
    assert finding.message == "Frozen model Event.parts contains mutable list contents"


def test_replaced_and_ambiguous_mixin_fields_are_quiet(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
            from typing import ClassVar
            from pydantic import BaseModel, ConfigDict
            class Event(BaseModel):
                model_config = ConfigDict(frozen=True)
            class Details(BaseModel):
                languages: list[str]
                _cache: list[str]
                names: ClassVar[list[str]] = []
            class Replaced(Details, Event):
                languages: tuple[str, ...]
            class Shared:
                languages: ClassVar[tuple[str, ...]] = ()
            class Hidden(Shared, Details, Event):
                pass
            class Narrow(Details):
                languages: tuple[str, ...]
            class Narrowed(Narrow, Event):
                pass
            class Thawed(Details, Event):
                model_config = ConfigDict(frozen=False)
            class Unused(Details):
                pass
            """,
        },
    )

    assert violations(root, _SELECTED) == []
