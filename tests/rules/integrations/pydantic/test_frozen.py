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
