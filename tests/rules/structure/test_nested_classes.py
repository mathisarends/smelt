from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "layout/forbidden-nested-class"
SELECT = CheckOptions(select=(RULE,))
CONFIG = "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n"


@pytest.mark.parametrize(
    "path", ["app/model.py", "tests/test_model.py", "tests/support.py"]
)
def test_reports_class_members_in_source_and_tests(tmp_path: Path, path: str) -> None:
    root = _project(
        tmp_path,
        """
        class TestValidate:
            class ResponseModel(BaseModel):
                name: str

            def check(self):
                return self.ResponseModel(name="ok")
        """,
        path=path,
    )
    assert violations(root) == []
    [found] = violations(root, SELECT)
    assert (found.path, found.line, found.column) == (path, 2, 11)
    assert found.expected == {
        "class": "ResponseModel",
        "owner": "TestValidate",
        "scope": "class",
        "automatic_extraction": False,
    }
    assert found.fix is None


def test_preserves_function_local_test_doubles_in_custom_test_roots(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG.replace("[tests]", "[specs]"),
            "app/__init__.py": "",
            "specs/test_orders.py": """
                def test_order():
                    class FakeClock:
                        def now(self): return 1
                    assert FakeClock().now() == 1

                class TestOrders:
                    class Response: pass
                    def test_order(self):
                        class FakeRepository: pass
                        assert FakeRepository()
            """,
        },
    )
    [found] = violations(root, SELECT)
    assert found.expected is not None
    assert found.expected["class"] == "Response"


def test_reports_local_class_but_not_its_methods(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        async def read():
            class Record:
                def load(self, value):
                    return value
            return Record()
        """,
    )
    [found] = violations(root, SELECT)
    assert found.expected is not None
    assert found.expected["scope"] == "function"
    assert found.hint is not None
    assert "module" in found.hint


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("class Client:\n    def run(self): pass", id="module-class"),
        pytest.param("if enabled:\n    class Client: pass", id="module-branch"),
        pytest.param(
            "def handler(routes):\n"
            "    class Handler(BaseHTTPRequestHandler):\n"
            "        def get(self): return routes.get(self.path)\n"
            "    return Handler",
            id="handler-factory",
        ),
        pytest.param(
            "def load():\n    import yaml\n"
            "    class Loader(yaml.SafeLoader): pass\n    return Loader",
            id="optional-local-base",
        ),
        pytest.param(
            "def factory(label):\n    class Item:\n        name = label\n    return Item",
            id="class-body",
        ),
        pytest.param(
            "class Client:\n    base = choose()\n    class Item(base): pass",
            id="outer-class-base",
        ),
        pytest.param(
            "def factory(registry):\n    @registry.bind\n    class Item: pass\n    return Item",
            id="registration",
        ),
        pytest.param(
            "def factory(key):\n    def make():\n        class Item:\n"
            "            def read(self): return key\n        return Item\n    return make",
            id="grandparent",
        ),
        pytest.param(
            "def factory[T]():\n    class Item:\n        value: T\n    return Item",
            id="enclosing-type-parameter",
        ),
    ],
)
def test_allows_module_classes_and_local_dependencies(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), SELECT) == []


def test_blocks_do_not_create_scopes(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        class Client:
            if enabled:
                class Request: pass
            def load(self):
                with lock:
                    class Result: pass
                return Result()
        """,
    )
    assert [v.line for v in violations(root, SELECT)] == [3, 6]


def _project(tmp_path: Path, source: str, *, path: str = "app/model.py") -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": CONFIG, "app/__init__.py": "", path: source},
    )
