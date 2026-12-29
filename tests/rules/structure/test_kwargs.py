from pathlib import Path

import pytest

from smelt.engine.check import CheckOptions
from tests.helpers import add_packs, codes_at, violations, write_project

_RULE = "typing/implicit-keyword-contract"
_SELECTED = CheckOptions(select=(_RULE,))
_CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
_MODELS = """\
    from dataclasses import dataclass
    from typing import Any, NamedTuple, TypedDict, Unpack

    from library import Remote
    from pydantic import BaseModel, ConfigDict

    class Options(TypedDict, total=False):
        retries: int

    class Text(BaseModel):
        title: str

    class Entry(Text):
        evidence: str

    class Loose(BaseModel):
        model_config = ConfigDict(extra="allow")
        title: str

    class Wrapped(Remote):
        title: str

    class Kept(Remote, extra="allow"):
        title: str

    @dataclass(frozen=True)
    class Point:
        x: int

    class Size(NamedTuple):
        width: int

    class Client:
        def __init__(self, host: str) -> None:
            self.host = host

    def connect(host: str, retries: int = 1) -> None: ...
    def typed(**options: Unpack[Options]) -> None: ...
    def record(**attributes: Any) -> None: ...
    def stamp() -> dict[str, Any]: ...
    def options() -> Options: ...
    """


def _calls(root: Path, body: str) -> Path:
    source = (
        "import json\n"
        "from dataclasses import asdict\n"
        "from typing import Any\n"
        "import library\n"
        "from app import models\n"
        "from app.models import (Client, Entry, Kept, Loose, Options, Point, Size, Text, Wrapped,\n"
        "    connect, options, record, stamp, typed)\n"
        f"def run(data, text: Text, named: Options, raw: dict[str, Any], call):\n"
        f"    {body}\n"
    )
    return write_project(
        root,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/models.py": _MODELS,
            "app/calls.py": source,
        },
    )


def test_whole_mapping_data_does_not_hide_fixed_keywords(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                def count(metric: str, /, **labels: object): emit(metric, labels)
                def pairs(**labels: object): return list(labels.items())
                def by_key(key, /, **options): return options.get(key)
                def lookup(**options): return options.get("retries")
                def present(**fields): return "name" in fields
                def absent(**fields): return "name" not in fields.keys()
                def update(**options): return {**options, "version": 1}
                def aliased(**options):
                    fields = options
                    return fields["name"]
                """,
        },
    )

    found = violations(root, _SELECTED)

    assert [v.line for v in found] == [4, 5, 6, 8]


@pytest.mark.parametrize(
    "body",
    [
        "def inner(): return options['retries']\n    return inner",
        "log(options)\n    def inner(): return send(**options)\n    return inner",
        "fields: dict = options\n    return fields['name']",
        "if flag: options = {}\n    return options['name']",
        "match options:\n        case {'retries': value}: return value",
        "match options:\n        case {'a': 1} | {'b': 2} as found: return found",
        "del options['trace']\n    return options",
        "options['count'] += 1\n    return options",
        "return options.keys() - {'host', 'port'}",
        "return set(options) <= {'host', 'port'}",
        "return lambda x=options['name']: x",
        "return lambda other: options['name']",
        "return [options for options in options['rows']]",
        "return {**options, 'name': options['name']}",
        "return {key: options['name'] for key in rows}",
        "result = [options for options in rows]\n    return options['name']",
    ],
    ids=[
        "closure",
        "forwarded-in-closure",
        "annotated-alias",
        "conditional-rebinding",
        "match",
        "match-alternatives",
        "delete",
        "augmented",
        "key-difference",
        "key-subset",
        "lambda-default",
        "lambda-closure",
        "comprehension-iterable",
        "copy-with-lookup",
        "dict-comprehension-closure",
        "after-comprehension",
    ],
)
def test_a_literal_key_reveals_the_contract(tmp_path: Path, body: str) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": f"def configure(flag, **options):\n    {body}\n",
        },
    )

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/__init__.py", 1)]


@pytest.mark.parametrize(
    "body",
    [
        "def inner(): return emit(labels)\n    return inner",
        "def inner(labels): return labels['name']\n    return emit(labels, inner)",
        "labels['version'] = 1\n    return emit(labels)",
        "labels = parse(labels)\n    return labels['name']",
        "return labels.keys() - reserved",
        "return {**labels}",
        "return lambda labels: labels['name']",
        "return [labels['name'] for labels in rows]",
        "return {labels['name'] for _, labels in rows}",
        "return (labels['name'] for labels in rows if labels['enabled'])",
        "return {labels['key']: labels['value'] for labels in rows}",
        "match labels:\n        case {**rest}: return rest",
    ],
    ids=[
        "closure",
        "shadowing-closure",
        "added-key",
        "rebinding",
        "computed-keys",
        "mapping-copy",
        "lambda-shadow",
        "list-shadow",
        "set-unpacked-shadow",
        "generator-shadow",
        "dict-shadow",
        "match-all",
    ],
)
def test_a_mapping_without_literal_reads_stays_data(tmp_path: Path, body: str) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": f"def count(reserved, /, **labels):\n    {body}\n",
        },
    )

    assert violations(root, _SELECTED) == []


def test_open_signatures_include_consumers_that_also_forward_keywords(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\nrules: {typing/implicit-keyword-contract: on}\n",
            "app/__init__.py": """\
                from typing import Any as Anything

                def create(**fields):
                    return fields["name"]

                async def wrapper(**options: Anything):
                    options.pop("trace", None)
                    return await send(**options)

                class Service:
                    @classmethod
                    def parse(cls, **values: object):
                        return values["name"]
                """,
        },
    )
    found = violations(root)
    assert codes_at(found) == [
        ("typing/implicit-keyword-contract", "app/__init__.py", 3),
        ("typing/implicit-keyword-contract", "app/__init__.py", 6),
        ("typing/implicit-keyword-contract", "app/__init__.py", 12),
    ]
    assert found[1].expected == {
        "function": "wrapper",
        "parameter": "options",
        "kind": "Any",
    }


def test_forwarders_typed_keywords_and_external_signatures_stay_quiet(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": "version: 5\nproject: {root_packages: [app]}\n",
            "app/__init__.py": """\
                from typing import Any, Unpack

                async def forward(*args, **kwargs: Any):
                    return await send(*args, **kwargs)

                def options(**fields: Unpack[Options]):
                    return fields

                def decorate(*args: P.args, **kwargs: P.kwargs):
                    return kwargs

                def labels(**values: str):
                    return values

                def abstract(**values): ...

                class Child(Parent):
                    @override
                    def callback(self, **fields):
                        return fields

                    def __init__(self, **fields):
                        self.fields = fields
                """,
        },
    )
    assert violations(root, _SELECTED) == []


def test_a_copied_record_hides_the_fields_the_call_passes(tmp_path: Path) -> None:
    root = _calls(tmp_path, 'return Entry(**text.model_dump(), evidence="run-1")')

    found = violations(root, CheckOptions(select=(_RULE,), paths=("app/calls.py",)))

    assert codes_at(found) == [(_RULE, "app/calls.py", 9)]
    assert found[0].column == 18
    assert found[0].message == (
        "**text.model_dump() hides which declared parameters of Entry this call passes"
    )
    assert found[0].expected == {
        "callee": "Entry",
        "argument": "text.model_dump()",
        "record_dump": True,
    }


@pytest.mark.parametrize(
    "call",
    [
        "Point(**asdict(data))",
        "Point(**vars(data))",
        "Wrapped(**text.model_dump())",
        "Text(**data)",
        "Text(**raw)",
        "Text(**json.loads(data))",
        "Text(**{**raw, **data})",
        "Text(**(raw or {}))",
        "Size(**raw)",
        "Client(**raw)",
        "connect(**raw)",
        "connect(**stamp())",
        "typed(**raw)",
        "models.connect(**raw)",
        "models.Text(**raw)",
    ],
)
def test_untyped_mappings_hide_what_a_declared_project_callee_receives(
    tmp_path: Path, call: str
) -> None:
    root = _calls(tmp_path, call)

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/calls.py", 9)]


@pytest.mark.parametrize(
    "call",
    [
        "call(**raw)",
        "call.method(**raw)",
        "library.connect(**raw)",
        "'{title}'.format(**text.model_dump())",
        "Wrapped(**raw)",
        "record(**raw)",
        "Loose(**raw)",
        "Loose(**text.model_dump())",
        "Kept(**text.model_dump())",
        "connect(**named)",
        "connect(**options())",
        "connect(**Options(retries=2))",
        "connect(**(named or {}))",
        "connect(**{'host': data})",
        "Text.model_validate(raw)",
        "Text(title=text.title)",
    ],
)
def test_dynamic_callees_and_typed_mappings_stay_quiet(
    tmp_path: Path, call: str
) -> None:
    root = _calls(tmp_path, call)

    assert violations(root, _SELECTED) == []


def test_methods_and_class_receivers_are_followed_to_their_definition(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/base.py": """\
                class Base:
                    def save(self, title: str) -> None: ...
                    def change(self, **sections: int) -> None: ...
                """,
            "app/editor.py": """\
                from dataclasses import dataclass
                from typing import Any, Unpack

                from .base import Base

                @dataclass
                class Editor(Base):
                    title: str

                    @classmethod
                    def load(cls, data: dict[str, Any]) -> "Editor":
                        return cls(**data)

                    def rename(self, data: dict[str, Any]) -> None:
                        self.save(**data)
                        self.change(**data)
                        self.unknown(**data)

                def wrap(cls, data):
                    return cls(**data)

                def forward(**options: Any):
                    return Editor(**options)
                """,
        },
    )

    found = violations(root, _SELECTED)

    assert [(v.line, v.message) for v in found] == [
        (12, "**data hides which declared parameters of Editor this call passes"),
        (15, "**data hides which declared parameters of save this call passes"),
        (23, "**options hides which declared parameters of Editor this call passes"),
    ]


_KEYS = """\
    from typing import TypedDict

    class KeyArguments(TypedDict):
        key: str

    class Base:
        def inherited(self) -> KeyArguments: ...

    class Stroke(Base):
        def arguments(self) -> KeyArguments: ...
        async def fetched(self) -> KeyArguments: ...
        def untyped(self) -> dict[str, str]: ...
        @classmethod
        def default(cls) -> KeyArguments: ...

    class Target:
        def dispatch(self, *, key: str) -> None: ...
    """


def _dispatch(root: Path, body: str) -> Path:
    lines = "".join(f"    {line}\n" for line in body.splitlines())
    source = (
        "from app import keys\n"
        "from app.keys import Stroke, Target\n"
        "async def run(target: Target, stroke: Stroke, other):\n"
        f"{lines}"
    )
    return write_project(
        root,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/keys.py": _KEYS,
            "app/use.py": source,
        },
    )


@pytest.mark.parametrize(
    "body",
    [
        "target.dispatch(**stroke.arguments())",
        "arguments = stroke.arguments()\ntarget.dispatch(**arguments)",
        "target.dispatch(**Stroke().arguments())",
        "arguments = Stroke().arguments()\ntarget.dispatch(**arguments)",
        "target.dispatch(**keys.Stroke().arguments())",
        "local = Stroke()\ntarget.dispatch(**local.arguments())",
        "local: Stroke = other()\ntarget.dispatch(**local.arguments())",
        "target.dispatch(**stroke.inherited())",
        "target.dispatch(**await stroke.fetched())",
        "target.dispatch(**Stroke.default())",
    ],
)
def test_a_typed_dict_returned_by_a_method_names_the_keys(
    tmp_path: Path, body: str
) -> None:
    root = _dispatch(tmp_path, body)

    assert violations(root, _SELECTED) == []


@pytest.mark.parametrize(
    "body",
    [
        "target.dispatch(**stroke.untyped())",
        "target.dispatch(**Stroke().untyped())",
        "target.dispatch(**stroke.unknown())",
        "target.dispatch(**other.arguments())",
        "target.dispatch(**other().arguments())",
        "Stroke = other\ntarget.dispatch(**Stroke().arguments())",
        "local = Stroke()\nlocal = other\ntarget.dispatch(**local.arguments())",
    ],
)
def test_a_method_whose_result_names_no_keys_is_still_reported(
    tmp_path: Path, body: str
) -> None:
    root = _dispatch(tmp_path, body)

    line = 3 + len(body.splitlines())
    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/use.py", line)]


def test_only_stable_typed_parameters_expose_project_methods(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": "",
            "app/service.py": """\
            class Writer:
                async def save(self, *, title: str) -> None: ...
                def extra(self, **kw: int): ...
            """,
            "app/use.py": """\
            from typing import TypedDict
            from fastapi_canon import Inject as Dependency
            from .service import Writer as W
            class Local(W): ...
            class Fields(TypedDict):
                title: str
            async def write(body, writer: Local, fields: Fields):
                await writer.save(**body.model_dump())
                await writer.save(**fields)
                writer.extra(**body.model_dump())
            async def route(body, *, writer: Dependency[W]):
                await writer.save(**body.model_dump())
            def skip(body, a: Other[W], b: W | None, c: W, d: External):
                a.save(**body.model_dump())
                b.save(**body.model_dump())
                c = other
                c.save(**body.model_dump())
                d.save(**body.model_dump())
            """,
            "app/shadow.py": """\
            from fastapi_canon import Inject
            from .service import Writer
            Inject = other
            def route(body, writer: Inject[Writer]):
                writer.save(**body.model_dump())
            """,
        },
    )
    add_packs(root, "fastapi-canon")
    found = violations(root, _SELECTED)
    assert [(v.path, v.line) for v in found] == [("app/use.py", 8), ("app/use.py", 12)]


def test_callees_that_accept_more_than_they_declare_stay_quiet(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                import functools
                from dataclasses import dataclass
                from enum import Enum

                import library

                @library.command
                def decorated(host: str) -> None: ...

                class Meta(type):
                    def __call__(cls, **fields): ...

                class Built(metaclass=Meta):
                    host: str

                class Registered(library.Model, table=True):
                    host: str

                @library.record
                class Recorded:
                    host: str

                class Parent:
                    def __init__(self, host: str) -> None:
                        self.host = host

                class Child(Parent):
                    def __init__(self, **options: object) -> None:
                        super().__init__(**options)

                class Handler:
                    callback = None

                    def run(self, raw):
                        self.callback(**raw)
                        self.run.retry(**raw)

                def run(raw):
                    decorated(**raw)
                    Built(**raw)
                    Registered(**raw)
                    Recorded(**raw)
                    Child(**raw)
                    functools.partial(decorated, **raw)
                    decorated.retry(**raw)
                    {"key": decorated}["key"](**raw)
                """,
        },
    )

    assert violations(root, _SELECTED) == []


def test_a_local_name_is_not_the_project_callee(tmp_path: Path) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                def connect(host: str) -> None: ...

                def parameter(connect, data):
                    connect(**data)

                def assigned(data):
                    connect = choose()
                    connect(**data)

                def imported(data):
                    from app.late import connect as late
                    late(**data)
                """,
            "app/late.py": "def connect(host: str) -> None: ...\n",
        },
    )

    assert codes_at(violations(root, _SELECTED)) == [(_RULE, "app/__init__.py", 12)]


def test_a_fixed_local_dictionary_is_reported_once_with_its_keys(
    tmp_path: Path,
) -> None:
    root = write_project(
        tmp_path,
        {
            "smelt.yml": _CONFIG,
            "app/__init__.py": """\
                def connect(host: str, retries: int) -> None: ...

                def once():
                    options = {"host": "a", "retries": 3}
                    connect(**options)

                def twice():
                    options = {"host": "a", "retries": 3}
                    print(len(options))
                    connect(**options)
                """,
        },
    )

    found = violations(root, _SELECTED)

    assert [(v.line, v.message) for v in found] == [
        (5, "**options hides fixed keyword arguments at its only call site"),
        (10, "**options hides which declared parameters of connect this call passes"),
    ]
