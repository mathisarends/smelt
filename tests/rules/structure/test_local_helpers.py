from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "layout/misplaced-local-helper"
SELECT = CheckOptions(select=(RULE,))
CONFIG = "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n"


def test_reports_independent_calls_and_callbacks_only_when_selected(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        """
        def bundle(origin):
            def pattern(url):
                return url.strip()
            return pattern(origin)

        class History:
            def items(self):
                def position(item):
                    return item.position
                return sorted(self.values, key=position)
        """,
    )
    assert violations(root) == []
    call, callback = violations(root, SELECT)
    assert (call.line, call.column, call.end_column) == (2, 9, 16)
    assert call.expected == {
        "helper": "pattern",
        "owner": "bundle",
        "destination": "module",
        "automatic_extraction": False,
    }
    assert callback.expected is not None
    assert (callback.expected["helper"], callback.expected["destination"]) == (
        "position",
        "module",
    )
    assert callback.fix is None


def test_receiver_only_helper_belongs_on_the_class(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        class Worker:
            async def start(self):
                async def drain():
                    await self.process.read()
                return create_task(drain())
        """,
    )
    [found] = violations(root, SELECT)
    assert found.expected is not None
    assert found.expected["destination"] == "method"
    assert found.hint is not None
    assert "private method" in found.hint


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "def calculate(values, factor):\n"
            "    def scale(value): return value * factor\n"
            "    return [scale(v) for v in values]",
            id="closure",
        ),
        pytest.param(
            "class Client:\n"
            "    def send(self, path):\n"
            "        def read(): return self.get(path)\n"
            "        return read()",
            id="more-than-self",
        ),
        pytest.param(
            "def build(value):\n    def read(value=value): return value\n    return read()",
            id="default",
        ),
        pytest.param(
            "def build(model):\n    def read(x: model): return x\n    return read(1)",
            id="annotation",
        ),
        pytest.param(
            "def build():\n    import api\n    def read(): return api.get()\n    return read()",
            id="local-import",
        ),
        pytest.param(
            "def build():\n    def read(): return 1\n    return read",
            id="factory",
        ),
        pytest.param(
            "def build():\n    @register\n    def read(): return 1\n    return read()",
            id="decorated",
        ),
        pytest.param(
            "def build():\n    def read(): return 1\n    read = other\n    return read()",
            id="rebound",
        ),
        pytest.param(
            "def build():\n    def read(): return 1\n"
            "    def use(read): return read()\n    return use",
            id="unrelated-parameter",
        ),
        pytest.param(
            "def build():\n    def read(): return 1\n"
            "    return [read() for read in handlers]",
            id="comprehension-shadow",
        ),
        pytest.param(
            "def build():\n    def read(): return 1\n    log(read())\n    return read",
            id="mixed-use",
        ),
        pytest.param(
            "def build(values):\n    if (limit := len(values)):\n        log(limit)\n"
            "    def take(): return limit\n    return take()",
            id="conditional-binding",
        ),
        pytest.param(
            "def build(options):\n    match options:\n"
            "        case {'key': key, **rest}: pass\n"
            "    def take(): return rest\n    return take()",
            id="match-rest",
        ),
        pytest.param(
            "def build():\n    def read(): return 1\n    return 2",
            id="unused",
        ),
        pytest.param(
            "def build():\n    count = 0\n    def inc():\n        nonlocal count\n        count += 1\n    inc()",
            id="nonlocal-write",
        ),
        pytest.param(
            "def build(self):\n    def read(): return self.get()\n    return read()",
            id="not-a-method",
        ),
        pytest.param(
            "class Client:\n    @staticmethod\n    def build(self):\n"
            "        def read(): return self.get()\n        return read()",
            id="static-method",
        ),
        pytest.param(
            "def build(t):\n    def run():\n        def read(): return t\n        return read()\n    return run()",
            id="transitive-capture",
        ),
        pytest.param(
            "class Client(Base):\n    def send(self):\n"
            "        def read(): return super().send()\n        return read()",
            id="enclosing-super",
        ),
        pytest.param(
            "class Client:\n    def name(self):\n"
            "        def read(): return __class__.__name__\n        return read()",
            id="enclosing-class-cell",
        ),
        pytest.param(
            "def build(items):\n    class Local: pass\n"
            "    def first(items: 'Local'): return items\n    return first(items)",
            id="quoted-annotation",
        ),
        pytest.param(
            "def build(items):\n    class Local: pass\n"
            "    def first(items: list['Local']): return items[0]\n"
            "    return first(items)",
            id="quoted-name-in-subscript",
        ),
        pytest.param(
            "def build(items):\n    class Local: pass\n"
            "    def first(items) -> Callable[['Local'], None]: return items[0]\n"
            "    return first(items)",
            id="quoted-name-in-return-type",
        ),
    ],
)
def test_preserves_local_dependencies_and_ambiguous_uses(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), SELECT) == []


def test_local_shadowing_does_not_make_a_closure(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        def total(values):
            def add[T](items: list[T]):
                values = list(items)
                return sum(values)
            return add(values)
        """,
    )
    [finding] = violations(root, SELECT)
    assert finding.expected is not None
    assert finding.expected["helper"] == "add"


def test_class_inside_the_helper_owns_its_super(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        class Client(Base):
            def build(self):
                def make():
                    class Item(Base):
                        def __init__(self):
                            super().__init__()
                    return Item()
                return make()
        """,
    )
    [finding] = violations(root, SELECT)
    assert finding.expected is not None
    assert finding.expected["helper"] == "make"


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param("Literal['Local', 'other']", id="literal"),
        pytest.param("te.Literal['Local']", id="literal-through-module"),
        pytest.param("Annotated[int, 'Local']", id="annotated-metadata"),
    ],
)
def test_strings_that_are_values_are_not_references(
    tmp_path: Path, annotation: str
) -> None:
    root = _project(
        tmp_path,
        "import typing_extensions as te\nfrom typing import Annotated, Literal\n"
        "def build(items):\n    class Local: pass\n"
        f"    def first(kind: {annotation}): return kind\n    return first(items)",
    )
    [finding] = violations(root, SELECT)
    assert finding.expected is not None
    assert finding.expected["helper"] == "first"


def test_skips_test_helpers(tmp_path: Path) -> None:
    root = _project(tmp_path, "def ready(): return True")
    (root / "tests/test_model.py").write_text(
        "def test_api():\n    def read(): return 1\n    assert read()\n",
        encoding="utf-8",
    )
    assert violations(root, SELECT) == []


def _project(tmp_path: Path, source: str) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG,
            "app/__init__.py": "",
            "app/model.py": source,
            "tests/test_model.py": "",
        },
    )
