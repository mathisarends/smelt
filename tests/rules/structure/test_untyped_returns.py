from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "typing/untyped-dict-return"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"


def _project(root: Path, source: str) -> Path:
    return write_project(
        root,
        {"smelt.yml": _CONFIG, "app/__init__.py": "", "app/records.py": source},
    )


def test_a_package_that_enables_the_rule_reports_its_untyped_results(
    tmp_path: Path,
) -> None:
    source = """\
        from typing import Any

        def screens() -> list[dict[str, Any]]:
            return []
        """
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG
            + f"overrides:\n  draft: {{match: app.draft, rules: {{{_RULE}: on}}}}\n",
            "app/__init__.py": "",
            "app/draft/__init__.py": source,
            "app/wire/__init__.py": source,
        },
    )

    found = violations(root)

    assert codes_at(found) == [(_RULE, "app/draft/__init__.py", 3)]
    assert found[0].column == 18
    assert found[0].message == (
        "screens returns list[dict[str, Any]], which names no fields"
    )


@pytest.mark.parametrize(
    "annotation",
    [
        "dict",
        "dict[str, object]",
        "Mapping[str, Any]",
        "dict[str, Any] | None",
        "dict[str, Any | None]",
        "dict[str, t.Optional[Any]]",
        "dict[str, t.Union[None, object]]",
        'dict[str, "Any"]',
        'dict[str, t.Annotated[Any, "metadata"]]',
        "dict[str, dict[str, Any]]",
        "Iterator[dict[str, Any]]",
        "tuple[int, dict[str, Any]]",
        '"dict[str, Any]"',
        "t.Dict[str, t.Any]",
    ],
)
def test_untyped_dictionaries_are_found_inside_other_types(
    tmp_path: Path, annotation: str
) -> None:
    root = _project(
        tmp_path,
        "import typing as t\n"
        "from collections.abc import Iterator, Mapping\n"
        "from typing import Any\n\n"
        f"def read() -> {annotation}: ...\n",
    )

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/records.py", 5)]


def test_an_alias_from_another_module_does_not_hide_the_dictionary(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "from .types import Payload\n",
            "app/types.py": """\
                from typing import Any, TypeAlias

                type Payload = dict[str, Any]
                Plain = dict[str, Any]
                Declared: TypeAlias = "dict[str, Any]"
                type Counts = dict[str, int]
                """,
            "app/read.py": """\
                from app import Payload
                from app.types import Counts, Declared, Plain

                def payload() -> Payload: ...
                def plain() -> list[Plain]: ...
                def declared() -> Declared: ...
                def counts() -> Counts: ...
                """,
        },
    )

    found = violations(root, _SELECTED)

    assert codes_at(found) == [(_RULE, "app/read.py", line) for line in (4, 5, 6)]
    assert found[0].expected == {
        "function": "payload",
        "returns": "Payload",
        "alias": True,
        "automatic_rewrite": False,
    }


def test_typed_values_records_and_dictated_signatures_stay_quiet(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        from collections.abc import Callable
        from typing import Any, TypedDict, TypeGuard, override

        from library import Schema

        class Screen(TypedDict):
            title: str

        def screen() -> Screen: ...
        def totals() -> dict[str, int]: ...
        def providers() -> dict[type[Any], object]: ...
        def grouped() -> dict[str, list[Any]]: ...
        def reader() -> Callable[[dict[str, Any]], dict[str, Any]]: ...
        def schema() -> Schema: ...
        def unknown(payload: dict[str, Any]): ...
        def is_object(value: object) -> TypeGuard[dict[str, Any]]: ...

        class Entry(Base):
            def to_dict(self) -> dict[str, Any]: ...
            def __getstate__(self) -> dict[str, Any]: ...

            @override
            def export(self) -> dict[str, Any]: ...
        """,
    )

    assert violations(root, _SELECTED) == []


def test_open_alias_follows_reexports_without_excusing_other_mappings(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG + "style: {comments: forbid}\n",
            "app/__init__.py": "from .types import Document as Schema\n",
            "app/types.py": """\
                from typing import Any
                # smelt: open-mapping -- OpenAPI extensions belong to the caller
                type Document = dict[str, Any]
                type Other = dict[str, Any]
                """,
            "app/read.py": """\
                from app import Schema as Node
                from app.types import Other
                type Index = dict[str, list[Node | None]]

                def nodes() -> "Index": ...
                def plain() -> Other: ...
                def mixed() -> tuple[Node, dict[str, object]]: ...
                def raw() -> dict[str, object]: ...
                """,
        },
    )
    options = CheckOptions(select=(_RULE, "layout/forbidden-comment"))
    found = violations(root, options)
    assert codes_at(found) == [(_RULE, "app/read.py", line) for line in (6, 7, 8)]
    assert "object" in str(found[-1].hint)


def test_open_mapping_requires_a_reason_and_an_explicit_open_alias(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        '''\
        from typing import Any
        # smelt: open-mapping --
        type Unexplained = dict[str, Any]
        # smelt: open-mapping -- no longer needed
        type Counts = dict[str, int]
        # smelt: open-mapping -- plain assignment
        Implicit = dict[str, Any]
        # smelt: open-mapping -- misplaced
        def raw() -> Unexplained: ...
        text = """
        # smelt: open-mapping -- only a string
        """
        def implicit() -> Implicit: ...
        ''',
    )
    options = CheckOptions(select=(_RULE, "typing/untyped-dict-field"))
    found = violations(root, options)
    assert [v.line for v in found] == [2, 4, 6, 8, 9, 13]
    assert "reason" in found[0].message
    assert "redundant" in found[1].message


def test_local_import_does_not_open_a_module_alias_of_the_same_name(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/wire.py": """\
                # smelt: open-mapping -- Plugin parameters
                type Data = dict[str, object]
                """,
            "app/records.py": """\
                type Data = dict[str, object]
                def plugin():
                    from .wire import Data
                    return Data
                def read() -> Data: ...
                """,
            "app/api.py": """\
                from .records import Data
                def plugin():
                    from .wire import Data
                    return Data
                def read() -> Data: ...
                """,
        },
    )
    assert codes_at(violations(root, _SELECTED)) == [
        (_RULE, "app/api.py", 5),
        (_RULE, "app/records.py", 5),
    ]


def test_only_direct_returns_of_open_library_results_are_exempt(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        import tomllib as toml
        from typing import Any, get_type_hints as hints
        from other import loads

        def read(fp) -> dict[str, Any]:
            if fp:
                return toml.load(fp)
            return toml.loads("")

        def annotations(target) -> dict[str, Any]:
            def holder(): return {}
            return hints(target, include_extras=True)

        def unrelated() -> dict[str, Any]: return loads("")
        def copy() -> dict[str, Any]: return dict(toml.loads(""))
        def mixed(flag) -> dict[str, Any]:
            if flag:
                return hints(mixed)
            return {"flag": flag}
        def empty() -> dict[str, Any]: ...
        def changed() -> dict[str, Any]:
            result = toml.loads("")
            result["key"] = 1
            return result
        """,
    )
    found = violations(root, _SELECTED)
    assert [v.line for v in found] == [14, 15, 16, 20, 21]


def test_shadowed_library_calls_cannot_excuse_a_result(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        import typing
        from tomllib import loads
        loads = custom
        def read() -> dict: return loads("")
        def hints(typing) -> dict: return typing.get_type_hints(hints)
        """,
    )
    assert [v.line for v in violations(root, _SELECTED)] == [4, 5]


def test_library_return_does_not_cover_nested_or_yielded_values(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        from typing import Any, Iterator
        from tomllib import loads
        def nested() -> dict[str, dict[str, Any]]:
            return loads("")
        def items() -> Iterator[dict[str, Any]]:
            yield {}
            return loads("")
        def sometimes(flag) -> dict:
            if flag:
                return
            return loads("")
        """,
    )
    assert [v.line for v in violations(root, _SELECTED)] == [3, 5, 8]


def test_marker_cannot_cover_a_whole_container_or_a_second_alias(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """\
        from typing import Any, TypeAlias
        # smelt: open-mapping -- Plugin parameters
        Args: TypeAlias = dict[str, Any]
        # smelt: open-mapping -- Contains an unrelated untyped dictionary too
        type Pair = tuple[Args, dict[str, Any]]
        def pair() -> Pair: ...
        def args() -> Args: ...
        """,
    )
    assert [v.line for v in violations(root, _SELECTED)] == [4, 6]


def test_only_the_callers_bindings_shadow_a_library_return(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        from tomllib import loads

        def unrelated(loads): return loads
        def direct() -> dict: return loads("")
        def shadowed(loads) -> dict: return loads("")
        def rebound() -> dict:
            loads = custom
            return loads("")
        def outer(loads):
            def nested() -> dict: return loads("")
        """,
    )
    assert [v.line for v in violations(root, _SELECTED)] == [5, 6, 10]


def test_writes_in_siblings_can_change_the_library_return(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """\
        from tomllib import loads
        import typing
        def change():
            global loads
            loads = custom
            typing.get_type_hints = custom
        def direct() -> dict: return loads("")
        def annotations() -> dict: return typing.get_type_hints(change)
        """,
    )
    assert [v.line for v in violations(root, _SELECTED)] == [7, 8]
