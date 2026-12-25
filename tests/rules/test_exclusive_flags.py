from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "modeling/mutually-exclusive-boolean-parameters"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"


def test_only_one_finding_per_rejected_pair(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
            from builtins import bool as Flag
            def write(a:bool, b:Flag):
                if a and b: raise ValueError()
                if b and a: raise TypeError()
            class Writer:
                async def write(self, *, append:bool=False, overwrite:bool=False):
                    if append and overwrite:
                        raise ValueError()
            """,
            "app/free.py": """\
            def safe(a: bool, b: bool):
                if a: send()
                if b: log()
            def untyped(a: bool, b):
                if a and b: raise ValueError()
            def wrapper(a: bool, b: Maybe[bool]):
                if a and b: raise ValueError()
            """,
            "app/shadow.py": "bool = custom\ndef f(a:bool,b:bool):\n    if a and b: raise ValueError()\n",
        },
    )
    assert violations(root) == []
    found = violations(root, _SELECTED)
    assert codes_at(found) == [
        (_RULE, "app/__init__.py", 3),
        (_RULE, "app/__init__.py", 7),
    ]
    assert found[1].expected == {
        "parameters": ["append", "overwrite"],
        "function": "write",
        "guard_line": 7,
        "definition_line": 6,
    }


@pytest.mark.parametrize(
    "body",
    [
        "if a or b: raise ValueError()",
        "if a and not b: raise ValueError()",
        "if a and b and c: raise ValueError()",
        "if a and a: raise ValueError()",
        "if a and b: log(); raise ValueError()",
        "if a and b: return",
        "if a and b: raise ValueError()\nelse: return",
        "a = c\nif a and b: raise ValueError()",
        "local = c\nif a and local: raise ValueError()",
        "if c:\n    if a and b: raise ValueError()",
        "def nested():\n    if a and b: raise ValueError()",
    ],
)
def test_other_boolean_decisions_stay_quiet(tmp_path: Path, body: str) -> None:
    source = "def write(a:bool,b:bool,c:bool):\n    " + body.replace("\n", "\n    ")
    root = write_project(tmp_path, {"smelt.yml": _CONFIG, "app/__init__.py": source})
    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("bool | None", "bool | None"),
        ("None | bool", "None | bool"),
        ("Optional[bool]", "Optional[bool]"),
        ("bool", "bool | None"),
    ],
)
def test_nullable_flags_stay_quiet(tmp_path: Path, first: str, second: str) -> None:
    source = (
        "from typing import Optional\n"
        f"def update(*, public: {first}, collaborative: {second}):\n"
        "    if public and collaborative: raise ValueError()\n"
    )
    root = write_project(tmp_path, {"smelt.yml": _CONFIG, "app/__init__.py": source})
    assert violations(root, _SELECTED) == []
