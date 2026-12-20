from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.analysis.errors import AnalysisError
from smelt.config import load_config
from smelt.config.errors import ConfigError
from smelt.engine.check import CheckOptions
from smelt.engine.guide import build_guide, resolve_guide_target
from smelt.engine.native_core import project_context
from tests.helpers import check, violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

    from smelt.diagnostics.violation import Violation

CONFIG = "version: 3\nproject: {root_packages: [app], test_roots: [tests]}\n"
FORBID = CONFIG + "style: {docstrings: forbid}\n"
INTERFACES = CONFIG + "style: {docstrings: interfaces}\n"


def _project(root: Path, files: dict[str, str], *, config: str = FORBID) -> None:
    write_project(root, {"smelt.yml": config, "app/__init__.py": "", **files})


def _found(root: Path) -> list[tuple[str | None, int | None, str, str | None]]:
    return [
        (v.path, v.line, *_kind(v))
        for v in violations(root)
        if v.code == "layout/forbidden-docstring"
    ]


def _kind(violation: Violation) -> tuple[str, str | None]:
    assert violation.expected is not None
    return violation.expected["kind"], violation.expected["definition"]


def test_forbid_reports_docstrings_and_strings_used_as_comments(
    tmp_path: Path,
) -> None:
    _project(
        tmp_path,
        {
            "app/orders.py": (
                '"""Orders."""\n'
                "class Order:\n"
                '    """An order."""\n'
                "    total: int = 0\n"
                '    """The total in cents."""\n\n'
                "    def pay(self):\n"
                '        """Pay it."""\n'
                "        x = 1\n"
                '        "a note"\n'
                "        return x\n\n"
                "if True:\n"
                '    "a block note"\n'
            )
        },
    )

    assert _found(tmp_path) == [
        ("app/orders.py", 3, "docstring", "Order"),
        ("app/orders.py", 5, "attribute", None),
        ("app/orders.py", 8, "docstring", "pay"),
        ("app/orders.py", 10, "string", None),
        ("app/orders.py", 14, "string", None),
    ]


def test_finding_explains_where_the_content_belongs(tmp_path: Path) -> None:
    _project(tmp_path, {"app/orders.py": 'def pay():\n    """Pay."""\n'})

    [finding] = violations(tmp_path)

    assert (finding.code, finding.message) == (
        "layout/forbidden-docstring",
        "style forbids docstrings",
    )
    assert finding.hint is not None
    assert finding.hint.startswith("Say it in the name, the types and a test")
    assert "style.docstring_readers" in finding.hint


def test_test_modules_are_checked_too(tmp_path: Path) -> None:
    _project(
        tmp_path,
        {
            "app/orders.py": "x = 1\n",
            "tests/test_orders.py": 'def test_pay():\n    """Paying works."""\n',
        },
        config=INTERFACES,
    )

    assert _found(tmp_path) == [("tests/test_orders.py", 2, "docstring", "test_pay")]


def test_interfaces_reports_an_exported_definition(tmp_path: Path) -> None:
    _project(
        tmp_path,
        {
            "app/__init__.py": "from .orders import Order\n__all__ = ['Order']\n",
            "app/orders.py": (
                "class Order:\n"
                '    """An order."""\n'
                "    total: int = 0\n"
                '    """The total in cents."""\n\n'
                "    def pay(self):\n"
                '        """Pay it."""\n'
            ),
        },
        config=INTERFACES,
    )

    assert _found(tmp_path) == [
        ("app/orders.py", 2, "docstring", "Order"),
        ("app/orders.py", 4, "attribute", None),
        ("app/orders.py", 7, "docstring", "pay"),
    ]
    assert {v.message for v in violations(tmp_path)} == {
        "style keeps attribute docstrings only on Protocols",
        "style keeps docstrings only on interfaces",
    }


PROTOCOL = (
    "{imports}\n"
    "\n"
    "class Sink({base}):\n"
    '    """Receives events in order."""\n'
    "    name: str\n"
    '    """Shown in logs."""\n'
    "    def emit(self, event):\n"
    '        """Deliver one event; raising fails the run."""\n'
    "    def __call__(self, event):\n"
    '        """Deliver like emit."""\n'
    "\n"
    "class MemorySink(Sink):\n"
    '    """Keeps events in memory."""\n'
    "    def emit(self, event):\n"
    '        """Deliver one event."""\n'
)


@pytest.mark.parametrize(
    ("imports", "base"),
    [
        ("from typing import Protocol", "Protocol"),
        ("import typing", "typing.Protocol"),
        ("from typing import Protocol, TypeVar; T = TypeVar('T')", "Protocol[T]"),
        ("import typing_extensions", "typing_extensions.Protocol"),
    ],
)
def test_interfaces_keeps_the_contract_of_a_protocol_but_not_its_implementation(
    tmp_path: Path, imports: str, base: str
) -> None:
    source = PROTOCOL.format(imports=imports, base=base)
    write_project(
        tmp_path,
        {"smelt.yml": INTERFACES, "app/__init__.py": "", "app/ports.py": source},
    )

    assert _found(tmp_path) == [
        ("app/ports.py", 13, "docstring", "MemorySink"),
        ("app/ports.py", 15, "docstring", "emit"),
    ]


ABSTRACT = (
    "import abc\n"
    "from abc import ABC, abstractmethod\n"
    "\n"
    "class Base(ABC):\n"
    "    pass\n"
    "\n"
    "class Store({header}):\n"
    '    """Keeps orders."""\n'
    "    {decorator}\n"
    "    def save(self, order):\n"
    '        """Persist it; raises Conflict on a stale version."""\n'
    "    def save_all(self, orders):\n"
    '        """Save each order."""\n'
    "\n"
    "class SqlStore(Store):\n"
    '    """Stores orders in SQL."""\n'
    "    def save(self, order):\n"
    '        """Persist it."""\n'
)


@pytest.mark.parametrize(
    ("header", "decorator"),
    [
        ("ABC", "@abstractmethod"),
        ("metaclass=abc.ABCMeta", "@abc.abstractmethod"),
        ("Base", "@abstractmethod"),
    ],
)
def test_interfaces_keeps_abstract_methods_but_not_concrete_ones_or_implementations(
    tmp_path: Path, header: str, decorator: str
) -> None:
    source = ABSTRACT.format(header=header, decorator=decorator)
    write_project(
        tmp_path,
        {"smelt.yml": INTERFACES, "app/__init__.py": "", "app/ports.py": source},
    )

    assert _found(tmp_path) == [
        ("app/ports.py", 13, "docstring", "save_all"),
        ("app/ports.py", 16, "docstring", "SqlStore"),
        ("app/ports.py", 18, "docstring", "save"),
    ]


PORT = (
    "from typing import Protocol\n\n"
    "class Sink(Protocol):\n"
    '    """Receives events."""\n'
    "    def emit(self, event):\n"
    '        """Deliver one event."""\n'
)


def test_forbid_reports_interfaces_too(tmp_path: Path) -> None:
    _project(tmp_path, {"app/ports.py": PORT}, config=FORBID)

    assert _found(tmp_path) == [
        ("app/ports.py", 4, "docstring", "Sink"),
        ("app/ports.py", 6, "docstring", "emit"),
    ]


@pytest.mark.parametrize("path", ["tests/test_ports.py", "tests/ports.py"])
def test_an_interface_in_a_test_module_keeps_its_contract(
    tmp_path: Path, path: str
) -> None:
    _project(tmp_path, {path: PORT}, config=INTERFACES)

    assert _found(tmp_path) == []


def test_test_support_obeys_the_docstring_policy_without_import_rules(
    tmp_path: Path,
) -> None:
    _project(
        tmp_path,
        {
            "tests/lifecycles.py": 'def released_on_exit(gate):\n    """Set the gate on exit."""\n    gate.set()\n'
        },
        config=INTERFACES,
    )

    [finding] = violations(tmp_path, CheckOptions(paths=("tests/lifecycles.py",)))

    assert (finding.code, finding.path, finding.line, finding.source_module) == (
        "layout/forbidden-docstring",
        "tests/lifecycles.py",
        2,
        None,
    )


def test_unparseable_test_support_cannot_pass_a_docstring_check(tmp_path: Path) -> None:
    _project(tmp_path, {"tests/fakes.py": "def broken(:\n"}, config=INTERFACES)

    with pytest.raises(AnalysisError, match=r"^tests/fakes\.py:1: syntax error:"):
        check(tmp_path)


REQUIRED = "rules: {layout/missing-interface-docstring: warning}\n"


def test_interfaces_agrees_with_the_rule_that_requires_interface_docstrings(
    tmp_path: Path,
) -> None:
    undocumented = PORT.replace('        """Deliver one event."""', "        ...")
    _project(tmp_path, {"app/ports.py": undocumented}, config=INTERFACES + REQUIRED)
    assert [v.code for v in violations(tmp_path)] == [
        "layout/missing-interface-docstring"
    ]

    write_project(tmp_path, {"app/ports.py": PORT})

    assert violations(tmp_path) == []


LEGACY = "overrides:\n  legacy: {match: app.legacy, %s}\n"


@pytest.mark.parametrize(
    ("config", "location"),
    [
        (FORBID + REQUIRED, r"style\.docstrings"),
        (
            CONFIG + REQUIRED + LEGACY % "style: {docstrings: forbid}",
            r"overrides\.legacy\.docstrings",
        ),
        (
            FORBID + LEGACY % "rules: {layout/missing-interface-docstring: hint}",
            r"style\.docstrings",
        ),
    ],
)
def test_forbid_contradicts_the_rule_that_requires_interface_docstrings(
    tmp_path: Path, config: str, location: str
) -> None:
    _project(tmp_path, {"app/legacy/__init__.py": ""}, config=config)

    with pytest.raises(
        ConfigError,
        match=f"{location}.*forbid contradicts layout/missing-interface-docstring",
    ):
        check(tmp_path)


def test_forbid_and_the_interface_rule_may_govern_separate_packages(
    tmp_path: Path,
) -> None:
    off = LEGACY % (
        "style: {docstrings: forbid}, rules: {layout/missing-interface-docstring: off}"
    )
    _project(tmp_path, {"app/legacy/__init__.py": ""}, config=CONFIG + REQUIRED + off)

    assert violations(tmp_path) == []


READERS = FORBID.replace(
    "style: {docstrings: forbid}",
    "style: {docstrings: forbid, docstring_readers: [harnessed.tool, pydantic.BaseModel]}",
)


def test_docstrings_that_code_reads_at_runtime_stay(tmp_path: Path) -> None:
    _project(
        tmp_path,
        {
            "app/base.py": (
                "from pydantic import BaseModel\n\n"
                "class Input(BaseModel):\n"
                '    """Tool input."""\n'
                "    query: str\n"
                '    """What to search for."""\n'
            ),
            "app/tools.py": (
                "import harnessed\n"
                "from harnessed import tool\n"
                "from app.base import Input\n\n"
                "@tool\n"
                "def search(query: str) -> str:\n"
                '    """Search the web."""\n\n'
                "@harnessed.tool(name='fetch')\n"
                "def fetch(url: str) -> str:\n"
                '    """Fetch a page."""\n\n'
                "class SearchInput(Input):\n"
                '    """Search input."""\n\n'
                "def helper():\n"
                '    """Not read."""\n'
            ),
        },
        config=READERS,
    )

    assert _found(tmp_path) == [("app/tools.py", 17, "docstring", "helper")]


IMPORT_OPTIONS = (
    "from pydantic import BaseModel, Field\n\n"
    "class ImportOptions(BaseModel):\n"
    '    """Limits applied when importing a catalog."""\n\n'
    "    batch_size: int = Field(default=100, ge=1)\n"
    '    """Maximum number of rows per request."""\n'
)
SCHEMA_READERS = (
    CONFIG
    + "style:\n  docstrings: interfaces\n  docstring_readers: [pydantic.BaseModel]\n"
)
CLASS_ONLY = SCHEMA_READERS + "  attribute_docstring_readers: []\n"


def test_an_empty_attribute_reader_list_keeps_only_the_class_description(
    tmp_path: Path,
) -> None:
    _project(tmp_path, {"app/imports.py": IMPORT_OPTIONS}, config=SCHEMA_READERS)
    assert _found(tmp_path) == []

    write_project(tmp_path, {"smelt.yml": CLASS_ONLY})

    [finding] = violations(tmp_path)
    assert _found(tmp_path) == [("app/imports.py", 7, "attribute", None)]
    assert finding.hint is not None
    assert "style.attribute_docstring_readers" in finding.hint

    repaired = IMPORT_OPTIONS.replace(
        'Field(default=100, ge=1)\n    """Maximum number of rows per request."""\n',
        "Field(\n"
        '        default=100, ge=1, description="Maximum number of rows per request."\n'
        "    )\n",
    )
    write_project(tmp_path, {"app/imports.py": repaired})

    assert violations(tmp_path) == []


def test_an_empty_attribute_reader_list_keeps_decorated_functions_and_protocols(
    tmp_path: Path,
) -> None:
    config = CLASS_ONLY.replace(
        "[pydantic.BaseModel]", "[harnessed.tool, pydantic.BaseModel]"
    )
    _project(
        tmp_path,
        {
            "app/tools.py": (
                "from harnessed import tool\n"
                "from typing import Protocol\n\n"
                "@tool\n"
                "def search(query: str) -> str:\n"
                '    """Search the web."""\n\n'
                "class Sink(Protocol):\n"
                "    name: str\n"
                '    """Shown in logs."""\n'
            )
        },
        config=config,
    )

    assert violations(tmp_path) == []


MODELS = {
    "app/base.py": (
        "from pydantic import BaseModel\n\n"
        "class Documented(BaseModel):\n"
        "    model_config = {'use_attribute_docstrings': True}\n"
    ),
    "app/models.py": (
        "from app.base import Documented\n"
        "from pydantic import BaseModel\n\n"
        "class Report(Documented):\n"
        '    """A published report."""\n'
        "    title: str\n"
        '    """Shown as the heading."""\n\n'
        "class Summary(Report):\n"
        '    """A shortened report."""\n'
        "    length: int\n"
        '    """Number of words."""\n\n'
        "class Draft(BaseModel):\n"
        '    """A report in progress."""\n'
        "    owner: str\n"
        '    """Who writes it."""\n\n'
        "class Outline:\n"
        '    """Not a model."""\n'
        "    heading: str\n"
        '    """Also not read."""\n'
    ),
}


def test_a_listed_base_keeps_attribute_docstrings_of_its_indirect_subclasses(
    tmp_path: Path,
) -> None:
    config = SCHEMA_READERS + "  attribute_docstring_readers: [app.base.Documented]\n"
    _project(tmp_path, MODELS, config=config)

    assert _found(tmp_path) == [
        ("app/models.py", 17, "attribute", None),
        ("app/models.py", 20, "docstring", "Outline"),
        ("app/models.py", 22, "attribute", None),
    ]


def test_an_attribute_reader_alone_does_not_keep_the_class_description(
    tmp_path: Path,
) -> None:
    config = CONFIG + (
        "style: {docstrings: forbid, attribute_docstring_readers: [app.base.Documented]}\n"
    )
    _project(tmp_path, MODELS, config=config)

    assert _found(tmp_path) == [
        ("app/models.py", 5, "docstring", "Report"),
        ("app/models.py", 10, "docstring", "Summary"),
        ("app/models.py", 15, "docstring", "Draft"),
        ("app/models.py", 17, "attribute", None),
        ("app/models.py", 20, "docstring", "Outline"),
        ("app/models.py", 22, "attribute", None),
    ]


def test_a_package_override_clears_an_inherited_attribute_reader_list(
    tmp_path: Path,
) -> None:
    config = SCHEMA_READERS + (
        "  attribute_docstring_readers: [pydantic.BaseModel]\n"
        "overrides:\n"
        "  api:\n"
        "    match: app.api\n"
        "    style: {attribute_docstring_readers: []}\n"
    )
    _project(
        tmp_path,
        {
            "app/imports.py": IMPORT_OPTIONS,
            "app/api/__init__.py": "",
            "app/api/imports.py": IMPORT_OPTIONS,
        },
        config=config,
    )

    assert _found(tmp_path) == [("app/api/imports.py", 7, "attribute", None)]


def test_the_rule_needs_the_policy_and_allow_exempts_a_package(
    tmp_path: Path,
) -> None:
    source = 'def pay():\n    """Pay."""\n'
    _project(
        tmp_path,
        {
            "app/orders.py": source,
            "app/legacy/__init__.py": "",
            "app/legacy/billing.py": source,
        },
        config=CONFIG,
    )
    assert _found(tmp_path) == []

    write_project(
        tmp_path,
        {
            "smelt.yml": FORBID
            + "overrides:\n  legacy:\n    match: app.legacy\n    style: {docstrings: allow}\n"
        },
    )

    assert _found(tmp_path) == [("app/orders.py", 2, "docstring", "pay")]


def test_a_scoped_ignore_entry_hides_the_finding(tmp_path: Path) -> None:
    config = (
        FORBID
        + "ignore:\n  - rule: layout/forbidden-docstring\n    paths: [app/cli.py]\n"
        + "    reason: argparse reads the docstring as the command description.\n"
    )
    _project(tmp_path, {"app/cli.py": 'def main():\n    """Run."""\n'}, config=config)

    assert check(tmp_path).report.violations == []


@pytest.mark.parametrize(
    ("mode", "instruction"),
    [
        (
            "forbid",
            "Write no class or function docstrings; say it in names, types and tests",
        ),
        (
            "interfaces",
            "Write docstrings only on Protocols with their members and on abstract"
            " classes with their abstract methods; say the rest in names, types and"
            " tests",
        ),
    ],
)
def test_the_guide_follows_the_mode(
    tmp_path: Path, mode: str, instruction: str
) -> None:
    _project(
        tmp_path,
        {"app/orders.py": "x = 1\n"},
        config=CONFIG + f"style: {{docstrings: {mode}}}\n",
    )
    loaded = load_config(tmp_path / "smelt.yml")
    ctx = project_context(loaded)

    guide = build_guide(ctx, resolve_guide_target(ctx, "app/orders.py"), loaded)

    instructions = {entry.code: entry.instruction for entry in guide.entries}
    assert instructions["layout/forbidden-docstring"] == instruction


READ_AT_RUNTIME = "; docstrings read at runtime stay: the docstring of a class deriving from or a function decorated with "


@pytest.mark.parametrize(
    ("readers", "suffix"),
    [
        (
            "docstring_readers: [harnessed.tool, pydantic.BaseModel]",
            READ_AT_RUNTIME
            + "harnessed.tool or pydantic.BaseModel, with the attribute docstrings of"
            " such a class",
        ),
        (
            "docstring_readers: [pydantic.BaseModel], attribute_docstring_readers: []",
            READ_AT_RUNTIME + "pydantic.BaseModel",
        ),
        (
            "docstring_readers: [pydantic.BaseModel],"
            " attribute_docstring_readers: [app.base.Documented]",
            READ_AT_RUNTIME + "pydantic.BaseModel and the attribute docstrings of a"
            " class deriving from app.base.Documented",
        ),
        ("docstring_readers: [], attribute_docstring_readers: []", ""),
    ],
)
def test_the_guide_names_the_readers_that_keep_docstrings(
    tmp_path: Path, readers: str, suffix: str
) -> None:
    _project(
        tmp_path,
        {"app/orders.py": "x = 1\n"},
        config=CONFIG + f"style: {{docstrings: forbid, {readers}}}\n",
    )
    loaded = load_config(tmp_path / "smelt.yml")
    ctx = project_context(loaded)

    guide = build_guide(ctx, resolve_guide_target(ctx, "app/orders.py"), loaded)

    instructions = {entry.code: entry.instruction for entry in guide.entries}
    assert instructions["layout/forbidden-docstring"] == (
        "Write no class or function docstrings; say it in names, types and tests"
        + suffix
    )


def test_the_guide_follows_a_package_override_of_the_attribute_readers(
    tmp_path: Path,
) -> None:
    config = SCHEMA_READERS + (
        "  attribute_docstring_readers: [pydantic.BaseModel]\n"
        "overrides:\n"
        "  api:\n"
        "    match: app.api\n"
        "    style: {attribute_docstring_readers: []}\n"
    )
    _project(
        tmp_path,
        {"app/orders.py": "x = 1\n", "app/api/__init__.py": ""},
        config=config,
    )
    loaded = load_config(tmp_path / "smelt.yml")
    ctx = project_context(loaded)

    instructions = {
        path: {
            entry.code: entry.instruction
            for entry in build_guide(
                ctx, resolve_guide_target(ctx, path), loaded
            ).entries
        }["layout/forbidden-docstring"]
        for path in ("app/orders.py", "app/api/__init__.py")
    }

    assert (
        "attribute docstrings of a class deriving from pydantic.BaseModel"
        in (instructions["app/orders.py"])
    )
    assert "attribute docstrings" not in instructions["app/api/__init__.py"]


@pytest.mark.parametrize("option", ["docstring_readers", "attribute_docstring_readers"])
def test_docstring_readers_must_be_qualified_names(tmp_path: Path, option: str) -> None:
    write_project(
        tmp_path,
        {"smelt.yml": CONFIG + f"style: {{{option}: [tool]}}\n"},
    )

    with pytest.raises(ConfigError, match=f"{option} entries must be qualified names"):
        load_config(tmp_path / "smelt.yml")
