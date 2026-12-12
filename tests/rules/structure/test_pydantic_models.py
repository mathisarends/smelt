from pathlib import Path

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project


def test_only_selected_input_packages_review_typed_dicts(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": """\
                version: 2
                project: {root_packages: [app]}
                style:
                  overrides:
                    inputs:
                      match: app.inputs
                      rules: {frameworks/prefer-pydantic-model: hint}
                """,
            "app/__init__.py": "from typing import TypedDict\nclass Options(TypedDict): ...\n",
            "app/inputs/__init__.py": """\
                from typing_extensions import TypedDict as Record
                import typing as t
                from pydantic import BaseModel
                from dataclasses import dataclass

                class User(Record):
                    name: str

                Address = t.TypedDict("Address", {"city": str})
                class Validated(BaseModel):
                    name: str

                @dataclass
                class Internal:
                    name: str
                """,
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        ("frameworks/prefer-pydantic-model", "app/inputs/__init__.py", 6),
        ("frameworks/prefer-pydantic-model", "app/inputs/__init__.py", 9),
    ]
    assert found[0].expected == {"name": "User", "kind": "class"}
    assert found[1].expected == {"name": "Address", "kind": "functional"}


def test_shadowed_and_foreign_constructors_stay_quiet(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 2\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                from typing import TypedDict
                from other import TypedDict as Local
                TypedDict = custom
                class Input(TypedDict): ...
                Options = Local("Options", {"key": str})
                """,
        },
    )
    assert (
        violations(root, CheckOptions(select=("frameworks/prefer-pydantic-model",)))
        == []
    )
