from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "typing/untyped-dict-return"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 3\nproject: {root_packages: [app]}\n"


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
            + f"overrides:\n  draft: {{match: app.draft, rules: {{{_RULE}: warning}}}}\n",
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
