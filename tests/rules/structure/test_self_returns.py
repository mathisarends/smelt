from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from smelt.engine.fixes import apply_fixes
from tests.helpers import (
    assert_imports_sorted,
    check,
    codes_at,
    violations,
    write_project,
)

if TYPE_CHECKING:
    from pathlib import Path

_RULE = "typing/prefer-self-return"
_SELECTED = CheckOptions(select=(_RULE,))


def _project(root: Path, source: str, *, python: str = "3.12") -> Path:
    return write_project(
        root,
        {
            "smelt.yml": (
                "version: 4\nproject:\n  root_packages: [app]\n"
                f'  python_version: "{python}"\n'
            ),
            "app/__init__.py": "",
            "app/order.py": source,
        },
    )


def _method(root: Path, method: str, *, header: str = "class Order:") -> Path:
    body = textwrap.indent(textwrap.dedent(method), "    ")
    return _project(root, f"{header}\n{body}\n")


def _fixed(root: Path) -> str:
    apply_fixes(check(root, _SELECTED), lambda: check(root, _SELECTED), unsafe=True)
    return (root / "app/order.py").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("method", "returned"),
    [
        ("@classmethod\ndef make(cls) -> Order:\n    return cls()", "cls(...)"),
        (
            "@classmethod\nasync def load(cls, key: int) -> Order:\n    return cls(key)",
            "cls(...)",
        ),
        ("def named(self) -> Order:\n    return self", "self"),
        ("def copy(self) -> Order:\n    return type(self)()", "type(self)(...)"),
        (
            "def copy(self) -> Order:\n    return self.__class__()",
            "self.__class__(...)",
        ),
        (
            "@classmethod\ndef make(cls) -> Order:\n"
            "    order = cls()\n    order.total = 1\n    return order",
            "cls(...)",
        ),
        (
            "@model_validator(mode='after')\ndef check(self) -> Order:\n    return self",
            "self",
        ),
        (
            "def named(self, key: int) -> Order:\n"
            "    if key:\n        return self\n    return type(self)()",
            "self",
        ),
        (
            "def named(self) -> Order:\n"
            "    def inner() -> int:\n        return 1\n    return self",
            "self",
        ),
    ],
)
def test_a_method_that_returns_its_own_type_is_reported(
    tmp_path: Path, method: str, returned: str
) -> None:
    root = _method(tmp_path, method)

    [finding] = violations(root, _SELECTED)

    assert finding.expected is not None
    assert finding.expected["returned"] == returned
    assert finding.expected["class"] == "Order"


@pytest.mark.parametrize(
    "annotation",
    [
        "Order",
        '"Order"',
        "Order | None",
        "None | Order",
        '"Order | None"',
        '"Order" | None',
        "Optional[Order]",
        'Optional["Order"]',
        '"Optional[Order]"',
    ],
)
def test_quoted_and_optional_annotations_are_reported(
    tmp_path: Path, annotation: str
) -> None:
    root = _project(
        tmp_path,
        "from typing import Optional\n\n"
        "class Order:\n"
        "    @classmethod\n"
        f"    def find(cls, key: int) -> {annotation}:\n"
        "        if not key:\n"
        "            return None\n"
        "        return cls()\n",
    )

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/order.py", 5)]


@pytest.mark.parametrize(
    "source",
    [
        "class Box[T]:\n    def same(self) -> Box[T]:\n        return self\n",
        "class Box[T, U]:\n    def same(self) -> Box[T, U]:\n        return self\n",
        "from typing import Generic\nclass Box(Generic[T]):\n"
        "    def same(self) -> 'Box[T]':\n        return self\n",
        "class Box[T]:\n    def same(self) -> Box[T] | None:\n        return self\n",
        "from typing import final\n@final\nclass Box:\n"
        "    def same(self) -> Box:\n        return self\n",
        "class Outer:\n    class Box:\n"
        "        def same(self) -> Outer.Box:\n            return self\n",
        "def build():\n    class Box:\n"
        "        def same(self) -> Box:\n            return self\n",
    ],
)
def test_generic_final_and_nested_classes_are_reported(
    tmp_path: Path, source: str
) -> None:
    root = _project(tmp_path, source)

    assert [v.code for v in violations(root, _SELECTED)] == [_RULE]


@pytest.mark.parametrize(
    "method",
    [
        "def named(self) -> Self:\n    return self",
        "def named(self) -> Base:\n    return self",
        "def named(self) -> Order | Failure:\n    return self",
        "def named(self) -> Order:\n    return Order()",
        "def named(self, other: Order) -> Order:\n    return other",
        "def named(self) -> Order:\n    if x:\n        return self\n    return Order()",
        "def named(self) -> Order:\n    self = other\n    return self",
        "def named(self: T) -> Order:\n    return self",
        "def named(self) -> Order | None:\n    return None",
        "def named(self) -> Order: ...",
        "def named(self) -> Order:\n    def inner():\n        return self\n    return inner()",
        "@classmethod\ndef make(cls) -> Order:\n    cls = other\n    return cls()",
        "@classmethod\ndef make(cls) -> Order:\n    return cls.default()",
        "@classmethod\ndef make(cls) -> Order:\n"
        "    order = cls()\n    order = change(order)\n    return order",
        "@classmethod\ndef make(cls) -> Order:\n    order: Order = cls()\n    return order",
        "@staticmethod\ndef make(cls) -> Order:\n    return cls()",
        "def __new__(cls) -> Order:\n    return cls()",
        "def __enter__(self) -> Order:\n    return self",
        "async def __aenter__(self) -> Order:\n    return self",
        "def __iadd__(self, other) -> Order:\n    return self",
        "def each(self) -> Order:\n    yield 1\n    return self",
    ],
)
def test_methods_with_another_result_type_stay_quiet(
    tmp_path: Path, method: str
) -> None:
    root = _method(tmp_path, method)

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "source",
    [
        "class Box[T]:\n    def same(self) -> Box[int]:\n        return self\n",
        "class Box[T, U]:\n    def same(self) -> Box[U, T]:\n        return self\n",
        "class Box(Base):\n    def same(self) -> Box[int]:\n        return self\n",
        "class Meta(type):\n    def same(cls) -> Meta:\n        return cls\n",
        "from abc import ABCMeta\nclass Meta(ABCMeta):\n"
        "    def same(cls) -> Meta:\n        return cls\n",
        "class Box:\n    def same(self) -> Box:\n        return self\nBox = wrap(Box)\n",
        "class Outer:\n    class Box:\n"
        "        def same(self) -> Outer:\n            return self\n",
        "def same(self) -> Box:\n    return self\n",
    ],
)
def test_other_specializations_metaclasses_and_rebound_names_stay_quiet(
    tmp_path: Path, source: str
) -> None:
    root = _project(tmp_path, source)

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    ("annotation", "rewritten"),
    [
        ("Order", "Self"),
        ('"Order"', "Self"),
        ("Order | None", "Self | None"),
        ('"None | Order"', "Self | None"),
        ('Optional["Order"]', "Optional[Self]"),
        ('"Optional[Order]"', "Self | None"),
    ],
)
def test_the_unsafe_fix_writes_self_and_imports_it(
    tmp_path: Path, annotation: str, rewritten: str
) -> None:
    source = (
        "from typing import Optional\n\n\n"
        "class Order:\n"
        f"    def named(self) -> {annotation}:\n"
        "        return self\n"
    )
    root = _project(tmp_path, source)

    [finding] = violations(root, _SELECTED)

    assert finding.fix is not None
    assert finding.fix.applicability == "unsafe"
    assert _fixed(root) == source.replace(
        "import Optional\n", "import Optional, Self\n"
    ).replace(f"-> {annotation}:", f"-> {rewritten}:")


@pytest.mark.parametrize(
    ("imports", "extended"),
    [
        pytest.param(
            "from typing import override\n",
            "from typing import Self, override\n",
            id="first",
        ),
        pytest.param(
            "from typing import TYPE_CHECKING, Any, TypeVar, overload\n",
            "from typing import TYPE_CHECKING, Any, Self, TypeVar, overload\n",
            id="between-classes",
        ),
        pytest.param(
            "from typing import TYPE_CHECKING, Any\n",
            "from typing import TYPE_CHECKING, Any, Self\n",
            id="last",
        ),
        pytest.param(
            "from typing import Any as A\nfrom typing import override\n",
            "from typing import Any as A\nfrom typing import Self, override\n",
            id="next-to-an-alias-statement",
        ),
        pytest.param(
            "from typing import (\n    Any,  # any\n    # about override\n"
            "    override,  # trailing\n)\n",
            "from typing import (\n    Any,  # any\n    Self,\n    # about override\n"
            "    override,  # trailing\n)\n",
            id="multi-line-between-comments",
        ),
        pytest.param(
            "from typing import (\n    TYPE_CHECKING,\n    Any,  # any (value)\n)\n",
            "from typing import (\n    TYPE_CHECKING,\n    Any,  # any (value)\n"
            "    Self,\n)\n",
            id="multi-line-last",
        ),
    ],
)
def test_an_import_that_ruff_accepts_stays_sorted(
    tmp_path: Path, imports: str, extended: str
) -> None:
    body = "\n\nclass Order:\n    def named(self) -> {}:\n        return self\n"
    root = _project(tmp_path, imports + body.format("Order"))
    assert_imports_sorted(root / "app")

    assert _fixed(root) == extended + body.format("Self")
    assert_imports_sorted(root / "app")


@pytest.mark.parametrize(
    ("imports", "extended"),
    [
        pytest.param(
            "from typing import override, Any\n",
            "from typing import override, Any, Self\n",
            id="unsorted",
        ),
        pytest.param(
            "from typing import (\n    override,\n    Any,\n)\n",
            "from typing import (\n    override,\n    Any,\n    Self,\n)\n",
            id="unsorted-multi-line",
        ),
        pytest.param(
            "from typing import Any as A, override as o\n",
            "from typing import Any as A, Self, override as o\n",
            id="combined-aliases",
        ),
        pytest.param(
            "from typing import Any, \\\n    override\n",
            "from typing import Any, Self, \\\n    override\n",
            id="backslash",
        ),
        pytest.param(
            "from typing import (\n    Any  # any\n)\n",
            "from typing import (\n    Any, Self  # any\n)\n",
            id="no-trailing-comma",
        ),
        pytest.param(
            "from typing import (Any,\n    TypeVar,)\n",
            "from typing import (Any,\n    Self,\n    TypeVar,)\n",
            id="names-next-to-the-parentheses",
        ),
    ],
)
def test_other_import_layouts_keep_their_order_and_text(
    tmp_path: Path, imports: str, extended: str
) -> None:
    body = "\n\nclass Order:\n    def named(self) -> {}:\n        return self\n"
    root = _project(tmp_path, imports + body.format("Order"))

    assert _fixed(root) == extended + body.format("Self")


def test_the_fix_uses_the_name_under_which_self_is_imported(tmp_path: Path) -> None:
    source = (
        "from typing_extensions import Self as Own\n\n\n"
        "class Order:\n"
        "    def named(self) -> Order:\n"
        "        return self\n"
    )
    root = _project(tmp_path, source, python="3.10")

    assert _fixed(root) == source.replace("-> Order", "-> Own")


def test_several_methods_share_one_import(tmp_path: Path) -> None:
    method = "    def {}(self) -> Order:\n        return self\n"
    source = "class Order:\n" + "".join(map(method.format, ("a", "b", "c")))
    root = _project(tmp_path, source)

    assert _fixed(root) == (
        "from typing import Self\n\n\n" + source.replace("-> Order", "-> Self")
    )


@pytest.mark.parametrize(
    ("python", "prefix", "module"),
    [("3.10", "", "typing_extensions"), ("3.12", "Self = object\n", "typing")],
)
def test_without_an_importable_self_the_finding_has_no_fix(
    tmp_path: Path, python: str, prefix: str, module: str
) -> None:
    root = _project(
        tmp_path,
        f"{prefix}class Order:\n    def named(self) -> Order:\n        return self\n",
        python=python,
    )

    [finding] = violations(root, _SELECTED)

    assert finding.fix is None
    assert finding.hint == f"Annotate the result with Self from {module}."


_SOURCE = """\
from __future__ import annotations


class Source:
    def for_user(self, user: str) -> Source | None:
        return self
"""


def _with_overrides(root: Path, **modules: str) -> Path:
    project = _project(root, _SOURCE)
    for name, source in modules.items():
        (project / f"app/{name}.py").write_text(source, encoding="utf-8")
    return project


@pytest.mark.parametrize(
    "annotation",
    [
        "Source",
        "Source | None",
        '"Source | None"',
        "Optional[Source]",
        "MaybeSource",
        "Local",
    ],
)
def test_an_override_that_names_another_class_of_the_family_withholds_the_fix(
    tmp_path: Path, annotation: str
) -> None:
    root = _with_overrides(
        tmp_path,
        remote=(
            "from typing import Optional\n"
            "from app.order import Source\n"
            "type MaybeSource = Source | None\n"
            "class Local(Source): ...\n"
            "class Remote(Source):\n"
            f"    def for_user(self, user: str) -> {annotation}:\n"
            "        return build(user)\n"
        ),
    )

    [finding] = violations(root, _SELECTED)

    assert finding.path == "app/order.py"
    assert finding.fix is None
    assert finding.expected is not None
    assert finding.expected["automatic_rewrite"] is False
    assert finding.expected["overrides"] == ["app.remote.Remote.for_user"]
    assert finding.hint == (
        "Annotate the result with Self from typing. In the same change, annotate the "
        "override Remote.for_user in app.remote with Remote or Self: it names another "
        "class, which does not fit Self."
    )
    assert _fixed(root) == _SOURCE


@pytest.mark.parametrize(
    "override",
    [
        "def for_user(self, user: str) -> Remote: return Remote()",
        "def for_user(self, user: str) -> Remote | None: return Remote()",
        "def for_user(self, user: str) -> Closer: return Closer()",
        "def for_user(self, user: str) -> Self: return self",
        "def for_user(self, user: str): return self",
        "def other(self) -> Source: return Source()",
    ],
)
def test_an_override_that_fits_self_keeps_the_fix(
    tmp_path: Path, override: str
) -> None:
    root = _with_overrides(
        tmp_path,
        remote=(
            "from typing import Self\n"
            "from app.order import Source\n"
            f"class Remote(Source):\n    {override}\n"
            "class Closer(Remote): ...\n"
        ),
    )

    [finding] = [v for v in violations(root, _SELECTED) if v.path == "app/order.py"]

    assert finding.fix is not None
    assert finding.hint == "Annotate the result with Self from typing."


def test_overrides_are_found_in_the_same_module_and_further_down(
    tmp_path: Path,
) -> None:
    override = "    def for_user(self, user: str) -> {}:\n        return build(user)\n"
    root = _project(
        tmp_path,
        _SOURCE
        + "\n\nclass Remote(Source):\n"
        + override.format("Source")
        + "\n\nclass Cached(Remote):\n"
        + override.format("Remote"),
    )

    [finding] = violations(root, _SELECTED)

    assert finding.fix is None
    assert finding.expected is not None
    assert finding.expected["overrides"] == [
        "app.order.Cached.for_user",
        "app.order.Remote.for_user",
    ]
    assert finding.hint is not None
    assert "the override Cached.for_user in app.order (and 1 more)" in finding.hint


def test_a_class_with_an_unrelated_base_of_the_same_name_is_no_override(
    tmp_path: Path,
) -> None:
    root = _with_overrides(
        tmp_path,
        remote=(
            "from vendor import Source\n"
            "class Remote(Source):\n"
            "    def for_user(self, user: str) -> Source:\n"
            "        return build(user)\n"
        ),
    )

    [finding] = violations(root, _SELECTED)

    assert finding.fix is not None


@pytest.mark.parametrize(
    ("imports", "extended"),
    [
        (
            "import abc\nfrom uuid import UUID\n\nfrom pydantic import BaseModel\n",
            "import abc\nfrom typing import Self\nfrom uuid import UUID\n\n"
            "from pydantic import BaseModel\n",
        ),
        (
            "import abc\n\nfrom .base import Base\n",
            "import abc\nfrom typing import Self\n\nfrom .base import Base\n",
        ),
        (
            "from .base import Base\n",
            "from typing import Self\n\nfrom .base import Base\n",
        ),
    ],
)
def test_a_new_import_statement_stays_sorted(
    tmp_path: Path, imports: str, extended: str
) -> None:
    body = "\n\nclass Order:\n    def named(self) -> {}:\n        return self\n"
    root = _project(tmp_path, imports + body.format("Order"))
    assert_imports_sorted(root / "app")

    assert _fixed(root) == extended + body.format("Self")
    assert_imports_sorted(root / "app")
