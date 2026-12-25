from pathlib import Path

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "modeling/duplicate-str-enum"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"


def test_complete_enums_group_across_modules_with_direct_conversions(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/a.py": """\
            from enum import StrEnum as Base
            class State(Base):
                A='a'
                B='b'
                C='c'
                @property
                def label(self): return self.name
            """,
            "app/b.py": """\
            import enum
            from .a import State as Input
            class Reply(enum.StrEnum):
                C='c'
                A='a'
                B='b'
            class Third(enum.StrEnum):
                A='a'
                B='b'
                C='c'
            def send(x:Input): return Reply(x.value)
            def copy(x:Input): return Third(x)
            def unknown(x:Input):
                x=other
                return Third(x)
            """,
            "app/c.py": """\
            from enum import StrEnum, auto
            class Partial(StrEnum):
                A='a'
                B='b'
            class Other(StrEnum):
                A='a'
                B='b'
                D='c'
            class Dynamic(StrEnum):
                A='a'
                B='b'
                C=auto()
            class Different(StrEnum):
                A='a'
                B='b'
                C='other'
            """,
        },
    )
    assert violations(root) == []
    found = violations(root, _SELECTED)
    assert codes_at(found) == [(_RULE, "app/a.py", 2)]
    data = found[0].expected
    assert data is not None
    assert [item["enum"] for item in data["definitions"]] == [
        "app.a.State",
        "app.b.Reply",
        "app.b.Third",
    ]
    assert [item["line"] for item in data["conversions"]] == [11, 12]


def test_shadowed_bases_and_imports_do_not_duplicate_declarations(
    tmp_path: Path,
) -> None:
    source = "from enum import StrEnum\nclass State(StrEnum):\n    A='a'\n    B='b'\n    C='c'\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": source,
            "app/other.py": source + "    _EXTRA='extra'\n",
            "app/shadow.py": source.replace(
                "class State", "StrEnum=other\nclass State"
            ),
            "app/export.py": "from app import State as Public\n",
        },
    )
    assert violations(root, _SELECTED) == []
    write_project(root, {"app/other.py": source})
    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/__init__.py", 2)]
