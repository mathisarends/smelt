from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

RULE = "layout/forbidden-nested-class"
SELECT = CheckOptions(select=(RULE,))
CONFIG = "version: 5\nproject: {root_packages: [app], test_roots: [tests]}\n"
EXAMPLE = """\
def build():
    class Plugin(Base):
        low = 1
        high = 2
    return Plugin
"""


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


def test_reviews_local_classes_in_custom_test_roots(tmp_path: Path) -> None:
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
                        class FakeRepository(Repository):
                            def list(self): return []
                        assert FakeRepository().list() == []
            """,
        },
    )
    assert [v.line for v in violations(root, SELECT)] == [2, 7]


def test_allows_single_use_doubles_in_async_tests(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        import pytest

        async def test_unavailable():
            class Broken(FakeZ2M):
                def connect(self):
                    raise OSError("tls handshake")

            class NoRetries(ReconnectPolicy):
                def __bool__(self):
                    return False

            with pytest.raises(ConnectionFailed):
                await Broken().client().connect(policy=NoRetries())

        async def test_read():
            class Adapter(Transport):
                async def request(self):
                    return {"values": [-1, None]}
            adapter = Adapter()
            assert await adapter.request() == {"values": [-1, None]}
        """,
        path="tests/test_client.py",
    )
    assert violations(root, SELECT) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "class Fake(Base):\n        flag = False\n        def read(self): return 1",
            id="attribute",
        ),
        pytest.param(
            "class Fake(Base):\n        def read(self): return 1\n"
            "        def write(self): return 2",
            id="two-methods",
        ),
        pytest.param(
            "@register\n    class Fake(Base):\n        def read(self): return 1",
            id="class-decorator",
        ),
        pytest.param(
            "class Fake(Plugin):\n        @tool\n        async def read(self): return 1",
            id="method-decorator",
        ),
        pytest.param(
            "class Fake(Base):\n        def read(self):\n"
            "            audit()\n            return 1",
            id="two-statements",
        ),
        pytest.param(
            "class Fake(Base):\n        def read(self): return 'x' * 10000",
            id="computed-result",
        ),
    ],
)
def test_reports_classes_beyond_minimal_doubles(tmp_path: Path, source: str) -> None:
    root = _project(
        tmp_path,
        f"def test_read():\n    {source}\n    check(Fake())",
        path="tests/test_read.py",
    )
    [found] = violations(root, SELECT)
    assert found.path == "tests/test_read.py"


@pytest.mark.parametrize(
    "use",
    [
        "first, second = Fake(), Fake()",
        "register(Fake)",
        "check(Fake, Fake())",
        "Fake = Other\n    check(Fake())",
        "pass",
    ],
)
def test_requires_one_direct_constructor_call(tmp_path: Path, use: str) -> None:
    root = _project(
        tmp_path,
        "def test_read():\n    class Fake(Base):\n"
        f"        def read(self): return 1\n    {use}",
        path="tests/test_read.py",
    )
    assert [v.line for v in violations(root, SELECT)] == [2]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("class Fake: pass", id="pass"),
        pytest.param("class Fake(Plugin, provides=True): ...", id="base-keyword"),
        pytest.param("class Fake(BaseModel):\n        name: str", id="annotation"),
        pytest.param("class Fake(Base):\n        limit = 3", id="assignment"),
        pytest.param(
            "@dataclass\n    class Fake(Event):\n        kind: str = 'indexed'",
            id="dataclass",
        ),
        pytest.param(
            "@dataclasses.dataclass(frozen=True)\n    class Fake: pass",
            id="dataclass-options",
        ),
        pytest.param("with lock:\n        class Fake: pass", id="block"),
    ],
)
def test_allows_single_declarations_in_tests(tmp_path: Path, source: str) -> None:
    root = _project(tmp_path, _test_with(source), path="tests/test_read.py")
    assert violations(root, SELECT) == []


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("class Fake:\n        'Not registered.'", id="docstring"),
        pytest.param(
            "class Fake(Base):\n        'Not registered.'\n        limit = 3",
            id="documented-attribute",
        ),
        pytest.param(
            "class Fake(Base):\n        low = 1\n        high = 2",
            id="two-attributes",
        ),
        pytest.param("class Fake(Base):\n        low, high = 1, 2", id="unpacking"),
        pytest.param("class Fake(Base):\n        low = high = 1", id="two-targets"),
        pytest.param("class Fake(Base):\n        Base.limit = 3", id="other-owner"),
        pytest.param("@register\n    class Fake: pass", id="class-decorator"),
        pytest.param(
            "@dataclass\n    @register\n    class Fake: pass", id="second-decorator"
        ),
        pytest.param(
            "@models.dataclass\n    class Fake:\n        name: str",
            id="other-dataclass",
        ),
    ],
)
def test_reports_classes_beyond_single_declarations(
    tmp_path: Path, source: str
) -> None:
    root = _project(tmp_path, _test_with(source), path="tests/test_read.py")
    [found] = violations(root, SELECT)
    assert found.expected is not None
    assert found.expected["class"] == "Fake"


def test_reports_every_copy_of_a_declaration(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        import pytest

        class Shared(Base):
            limit = 3

        def test_first():
            class Changed(Base): pass
            class Shared(Base):
                limit = 3
            check(Changed, Shared)

        def test_second():
            class Changed(Base):  # the same syntax in another layout
                pass

            class Renamed(Base): pass
            check(Changed, Renamed)

        def test_third():
            class Changed(Other): pass
            class Rejected(Plugin): pass
            with pytest.raises(TypeError):
                class Rejected(Plugin): pass
            check(Changed, Rejected)
        """,
        path="tests/test_copies.py",
    )
    assert [v.line for v in violations(root, SELECT)] == [7, 8, 13, 21]


@pytest.mark.parametrize(
    ("path", "owner"),
    [
        ("app/client.py", "test_read"),
        ("tests/support.py", "make_client"),
        ("tests/test_client.py", "make_client"),
    ],
)
@pytest.mark.parametrize("member", ["def read(self): return 1", "limit = 3"])
def test_limits_the_test_exceptions_to_test_functions(
    tmp_path: Path, path: str, owner: str, member: str
) -> None:
    root = _project(
        tmp_path,
        f"def {owner}():\n    class Fake(Base):\n        {member}\n    return Fake()",
        path=path,
    )
    assert [v.line for v in violations(root, SELECT)] == [2]


def test_only_exempts_definitions_inside_pytest_raises(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        """
        import pytest as pt
        from pytest import raises as rejected

        def test_definition():
            class Before:
                def read(self): return 1
            with pt.raises(TypeError):
                class Invalid(Plugin): pass
            with lock, rejected(ValueError, match="bad"):
                class Bad(Plugin): pass
            with other.raises(TypeError):
                class Unrelated:
                    def read(self): return 1
            class After:
                def read(self): return 1
        """,
        path="tests/test_definition.py",
    )
    assert [v.line for v in violations(root, SELECT)] == [5, 12, 14]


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
        pytest.param(
            "class Client(Base):\n    def model(self):\n"
            "        class Item(super().model()): pass\n        return Item",
            id="enclosing-super-in-header",
        ),
        pytest.param(
            "class Client:\n    def model(self):\n"
            "        class Item:\n            owner = __class__\n        return Item",
            id="enclosing-class-cell-in-body",
        ),
    ],
)
def test_allows_module_classes_and_local_dependencies(
    tmp_path: Path, source: str
) -> None:
    assert violations(_project(tmp_path, source), SELECT) == []


@pytest.mark.parametrize(
    ("body", "lines"),
    [
        pytest.param(
            "super().__init__()\n            self.fetched = 1", [3], id="super"
        ),
        pytest.param("return __class__.__name__", [3], id="class-cell"),
        pytest.param(
            "def read(): return __class__\n            return read()",
            [3],
            id="closure",
        ),
        pytest.param(
            "class Part(Base):\n"
            "                def read(self): return super().read()\n"
            "            return Part()",
            [3, 5],
            id="inner-class",
        ),
    ],
)
def test_reports_classes_that_refer_only_to_themselves(
    tmp_path: Path, body: str, lines: list[int]
) -> None:
    root = _project(
        tmp_path,
        "class Client(Base):\n    def model(self):\n"
        f"        class Item(Base):\n          def load(self):\n            {body}\n"
        "        return Item",
    )
    assert [v.line for v in violations(root, SELECT)] == lines


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param("'Cache'", id="quoted"),
        pytest.param("ClassVar['Cache']", id="subscript"),
        pytest.param("dict[str, 'Cache'] | None", id="union"),
        pytest.param("Callable[['Cache'], None]", id="parameter-list"),
        pytest.param("Annotated['Cache', Field()]", id="annotated-type"),
        pytest.param("Literal['Cache']", id="literal-of-unknown-origin"),
    ],
)
def test_quoted_names_can_refer_to_local_definitions(
    tmp_path: Path, annotation: str
) -> None:
    root = _project(
        tmp_path,
        "def load():\n    class Cache: pass\n"
        f"    class Record:\n        cache: {annotation}\n    return Cache, Record",
    )
    assert [v.line for v in violations(root, SELECT)] == [2]


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param("Literal['Cache', 'other']", id="literal"),
        pytest.param("list[typing.Literal['Cache']]", id="nested-literal"),
        pytest.param("Lit['Cache']", id="literal-alias"),
        pytest.param("Annotated[int, 'Cache']", id="annotated-metadata"),
        pytest.param("Annotated[int, Field(alias='Cache')]", id="call-argument"),
    ],
)
def test_strings_that_are_values_are_not_references(
    tmp_path: Path, annotation: str
) -> None:
    root = _project(
        tmp_path,
        "import typing\nfrom typing import Annotated, Literal, Literal as Lit\n"
        "def load():\n    class Cache: pass\n"
        f"    class Record:\n        cache: {annotation}\n    return Cache, Record",
    )
    assert [v.line for v in violations(root, SELECT)] == [4, 5]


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


@pytest.mark.parametrize(
    ("setting", "paths"),
    [
        pytest.param("{tests: allow}", ["app/model.py"], id="allow"),
        pytest.param(
            "{tests: forbid}",
            ["app/model.py", "specs/support.py", "specs/test_model.py"],
            id="forbid",
        ),
        pytest.param("{state: off, tests: allow}", [], id="off"),
    ],
)
def test_option_leaves_only_test_roots_out(
    tmp_path: Path, setting: str, paths: list[str]
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
                version: 6
                project: {{root_packages: [app], test_roots: [specs]}}
                rules: {{{RULE}: {setting}}}
            """,
            "app/__init__.py": "",
            "app/model.py": EXAMPLE,
            "specs/support.py": EXAMPLE,
            "specs/test_model.py": EXAMPLE,
        },
    )
    assert [v.path for v in violations(root)] == paths


def test_option_refines_the_rule_of_a_base(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "base.yml": f"version: 6\nrules: {{{RULE}: on}}\n",
            "smelt.yml": f"""
                version: 6
                extends: base.yml
                project: {{root_packages: [app]}}
                rules: {{{RULE}: {{tests: allow}}}}
            """,
            "app/__init__.py": "",
            "app/model.py": EXAMPLE,
            "tests/support.py": EXAMPLE,
        },
    )
    assert [v.path for v in violations(root)] == ["app/model.py"]


def test_option_makes_an_ignore_entry_for_tests_unused(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"""
                version: 6
                project: {{root_packages: [app]}}
                rules:
                  {RULE}: {{tests: allow}}
                  meta/unused-suppression: on
                ignore:
                  - {{rule: {RULE}, paths: ["tests/**"], reason: Examples stay local.}}
            """,
            "app/__init__.py": "",
            "tests/support.py": EXAMPLE,
        },
    )
    assert [v.code for v in violations(root)] == ["meta/unused-suppression"]


@pytest.mark.parametrize(
    ("policy", "message"),
    [
        pytest.param(
            f"rules: {{{RULE}: {{tests: sometimes}}}}", "tests", id="unknown-value"
        ),
        pytest.param(
            "rules: {layout/redundant-comment: {tests: allow}}",
            f"tests belongs to {RULE}",
            id="other-rule",
        ),
        pytest.param(
            f"overrides: [{{match: app, rules: {{{RULE}: {{tests: allow}}}}}}]",
            "set it in the root rules",
            id="package",
        ),
    ],
)
def test_rejects_the_option_outside_its_place(
    tmp_path: Path, policy: str, message: str
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": f"version: 6\nproject: {{root_packages: [app]}}\n{policy}\n",
            "app/__init__.py": "",
        },
    )
    with pytest.raises(ConfigError, match=message):
        violations(root)


def _test_with(source: str) -> str:
    return (
        "import dataclasses\nfrom dataclasses import dataclass\n\n"
        f"async def test_read():\n    {source}\n    check(Fake, Fake())"
    )


def _project(tmp_path: Path, source: str, *, path: str = "app/model.py") -> Path:
    return write_project(
        tmp_path,
        {"smelt.yml": CONFIG, "app/__init__.py": "", path: source},
    )
