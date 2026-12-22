from pathlib import Path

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
