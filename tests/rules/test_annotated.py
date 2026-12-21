from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import codes_at, violations, write_project

_RULE = "typing/duplicate-annotated-type"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 4\nproject: {root_packages: [app]}\n"


def test_repeated_contracts_count_functions_once(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
        from typing import Annotated
        from typing_extensions import Annotated as A
        def read(x:A[str, Path(alias='itemId')], y:A[str, Path(alias="itemId")]): ...
        def write(x:Annotated[str, Path(alias='itemId')]): ...
        def remove(*, x:A[str,Path(alias="itemId")]): ...
        def tenant(x:A[str,Path(alias='tenantId')]): ...
        """,
        },
    )
    assert violations(root) == []
    found = violations(root, _SELECTED)
    assert codes_at(found) == [(_RULE, "app/__init__.py", 3)]
    assert found[0].expected is not None
    assert found[0].expected["count"] == 3
    assert [entry["line"] for entry in found[0].expected["locations"]] == [3, 4, 5]


@pytest.mark.parametrize("factory", ["Field", "Query"])
def test_full_ordered_metadata_must_match(tmp_path: Path, factory: str) -> None:
    prefix = f"from typing import Annotated as A, overload\ndef a(x:A[int,{factory}(gt=0),tag]): ...\ndef b(x:A[int,{factory}(gt=0),tag]): ...\n"
    body = f"def c(x:A[int,{factory}(gt=0),tag]): ...\n"
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": prefix + body,
            "app/other.py": prefix
            + f"def c(x:A[int,tag,{factory}(gt=0)]): ...\ndef d(x:A[int,{factory}(gt=1),tag]): ...\n@overload\n"
            + body,
            "app/shadow.py": prefix + body + "A = other\n",
            "app/alias.py": prefix + "def c(x:Alias): ...\n",
            "app/single.py": f"from typing import Annotated as A\ndef f(x:A[int,{factory}(gt=0)], y:A[int,{factory}(gt=0)], z:A[int,{factory}(gt=0)]): ...\n",
        },
    )
    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/__init__.py", 2)]
