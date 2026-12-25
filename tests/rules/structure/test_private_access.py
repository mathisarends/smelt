from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from smelt.config import ConfigError
from smelt.engine.check import CheckOptions
from tests.helpers import violations, write_project

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = "version: 5\nproject: {root_packages: [app]}\n"
SELECT = CheckOptions(select=("visibility/foreign-private-access",))


def _symbol_project(tmp_path: Path, client: str, *, config: str = CONFIG) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": config,
            "app/__init__.py": "",
            "app/service.py": (
                "def _helper(): pass\nclass _Service: pass\n"
                "def public(): pass\n__version__ = '1'\n_secret = 1\n"
            ),
            "app/client.py": client,
        },
    )


@pytest.mark.parametrize(
    ("client", "target", "access"),
    [
        ("from .service import _helper", "app.service._helper", "import"),
        ("from app.service import _helper as shared", "app.service._helper", "import"),
        ("from .service import _Service", "app.service._Service", "import"),
        ("from .service import _secret", "app.service._secret", "import"),
        (
            "def run():\n    from .service import _helper",
            "app.service._helper",
            "import",
        ),
        ("import app.service\napp.service._helper()", "app.service._helper", "read"),
        ("import app.service as s\ns._helper()", "app.service._helper", "read"),
        ("from . import service as s\ns._helper()", "app.service._helper", "read"),
        (
            "def run():\n    import app.service as s\n    s._helper()",
            "app.service._helper",
            "read",
        ),
        (
            "import app.service as s\ndef run():\n    s._helper()",
            "app.service._helper",
            "read",
        ),
        (
            "import app.service as s\nclass Client:\n    def run(self): s._helper()",
            "app.service._helper",
            "read",
        ),
        (
            "import app.service as s\nf = lambda: s._helper()",
            "app.service._helper",
            "read",
        ),
        (
            "import app.service as s\nx = [s._helper() for item in items]",
            "app.service._helper",
            "read",
        ),
        (
            "import app.service as s\nclass Client:\n    s = object()\n    def run(self): s._helper()",
            "app.service._helper",
            "read",
        ),
    ],
)
def test_reports_project_private_imports_and_qualified_reads(
    tmp_path: Path, client: str, target: str, access: str
) -> None:
    root = _symbol_project(tmp_path, client)
    before = (root / "app/client.py").read_bytes()
    [finding] = violations(root, SELECT)
    assert finding.code == "visibility/foreign-private-access"
    assert finding.source_module == "app.client"
    assert finding.target_module == "app.service"
    assert finding.path == "app/client.py"
    assert finding.expected == {
        "kind": "symbol",
        "private_target": target,
        "defined_in": target,
        "access": access,
        "automatic_rewrite": False,
    }
    assert (root / "app/client.py").read_bytes() == before


@pytest.mark.parametrize(
    "client",
    [
        "from .service import public",
        "from .service import __version__",
        "from third_party.service import _helper",
        "from .service import _unknown",
        "from .service import *",
        "import app.service as s\ns.__version__",
        "import app.service as s\ns._unknown()",
        "import app.service as s\ns.public._member()",
        "from .service import public\npublic._member()",
        "def _helper(): pass\n_helper()",
        "_helper = 1\nfrom app.client import _helper",
        "import app.client as c\n_helper = 1\nc._helper",
        "import app.service as s\ns = unknown\ns._helper()",
        "import app.service as s\ndef run(s): s._helper()",
        "import app.service as s\nasync def run(*, s): s._helper()",
        "import app.service as s\ndef run():\n    s._helper()\n    s = fake",
        "import app.service as s\ndef run():\n    import third_party as s\n    s._helper()",
        "import app.service as s\nf = lambda s: s._helper()",
        "import app.service as s\nx = [s._helper() for s in items]",
        "import app.service as s\nx = {s._helper() for s in items}",
        "import app.service as s\nx = {s._helper(): 1 for s in items}",
        "import app.service as s\nx = (s._helper() for s in items)",
        "import app.service as s\nclass Client:\n    s = fake\n    result = s._helper()",
        "import app.service as s\ndef run():\n    global s\n    s._helper()",
        "import app.service as s\nfrom somewhere import *\ns._helper()",
        "import app.service as s\ntry:\n    pass\nexcept Exception as s:\n    s._helper()",
        "import app.service as s\nmatch value:\n    case s: s._helper()",
        "import app.service as s\nfor s in items:\n    s._helper()",
        "import app.service as s\nwith resource() as s:\n    s._helper()",
        "import app.service as s\ns._secret = 2",
    ],
)
def test_excludes_public_unknown_and_shadowed_receivers(
    tmp_path: Path, client: str
) -> None:
    assert violations(_symbol_project(tmp_path, client), SELECT) == []


def test_import_locations_and_multiline_suppression_are_alias_specific(
    tmp_path: Path,
) -> None:
    root = _symbol_project(
        tmp_path,
        "from .service import (\n"
        "    _helper as helper,  # smelt: ignore[visibility/foreign-private-access] -- Compatibility adapter.\n"
        "    _Service,\n)\n",
    )
    [finding] = violations(root, SELECT)
    assert (finding.line, finding.column) == (3, 5)
    assert finding.expected is not None
    assert finding.expected["private_target"] == "app.service._Service"


@pytest.mark.parametrize("policy", ["include", "ignore"])
def test_type_checking_policy_applies_to_imports_and_reads(
    tmp_path: Path, policy: str
) -> None:
    root = _symbol_project(
        tmp_path,
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from .service import _Service\n"
        "    import app.service as s\n"
        "    s._helper()\n"
        "s._helper()\n"
        "import app.service as runtime\n"
        "if TYPE_CHECKING:\n"
        "    runtime._helper()\n",
        config=CONFIG + f"architecture:\n  import_graph: {{type_checking: {policy}}}\n",
    )
    found = violations(root, SELECT)
    assert [v.line for v in found] == ([3, 5, 6, 9] if policy == "include" else [])


@pytest.mark.parametrize(
    ("initializer", "flagged"),
    [
        ("from .service import _helper as helper", False),
        ("from .service import _helper as _alias", True),
        ("from .service import _helper", True),
        ("if enabled:\n    from .service import _helper as helper", False),
        ("from other.service import _helper as helper", True),
        ("def run():\n    from .service import _helper as helper", True),
    ],
)
def test_only_own_initializer_public_reexports_are_exempt(
    tmp_path: Path, initializer: str, flagged: bool
) -> None:
    root = _symbol_project(tmp_path, "")
    write_project(
        root,
        {
            "smelt.yml": CONFIG.replace("[app]", "[app, other]"),
            "app/__init__.py": initializer,
            "app/_impl.py": "def _helper(): pass\n",
            "other/__init__.py": "",
            "other/service.py": "def _helper(): pass\n",
        },
    )
    assert bool(violations(root, SELECT)) is flagged


def test_public_reexport_stays_public_and_private_module_names_are_separate(
    tmp_path: Path,
) -> None:
    root = _symbol_project(
        tmp_path,
        "from . import helper\nfrom . import _impl\nimport app._impl\n"
        "app._impl._helper()\n",
    )
    write_project(
        root,
        {
            "app/__init__.py": "from ._impl import _helper as helper",
            "app/_impl.py": "def _helper(): pass\n",
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.line == 4
    assert finding.expected is not None
    assert finding.expected["private_target"] == "app._impl._helper"


def test_test_files_remain_exclusively_with_tst002(tmp_path: Path) -> None:
    root = _symbol_project(tmp_path, "")
    write_project(
        root,
        {"tests/test_service.py": "from app.service import _helper\n"},
    )
    found = violations(
        root,
        CheckOptions(
            select=("visibility/foreign-private-access", "tests/private-access")
        ),
    )
    assert [(v.code, v.path) for v in found] == [
        ("tests/private-access", "tests/test_service.py")
    ]


def test_rule_is_explicit_and_supports_package_overrides(tmp_path: Path) -> None:
    root = _symbol_project(tmp_path, "from .service import _helper")
    assert violations(root) == []
    [finding] = violations(
        root, CheckOptions(select=("visibility/foreign-private-access",))
    )
    assert [
        v.code
        for v in violations(
            root, CheckOptions(select=("visibility/foreign-private-access",))
        )
    ] == ["visibility/foreign-private-access"]
    write_project(
        root,
        {
            "smelt.yml": CONFIG
            + "rules: {visibility/foreign-private-access: on}\n"
            + "overrides:\n  caller:\n    match: app\n"
            + "    rules: {visibility/foreign-private-access: off}\n"
        },
    )
    assert violations(root, SELECT) == []
    write_project(
        root,
        {"smelt.yml": CONFIG + "rules: {visibility/foreign-private-access: on}\n"},
    )
    [finding] = violations(root)
    assert finding.rule == "visibility/foreign-private-access"


@pytest.mark.parametrize(
    ("definitions", "count"),
    [("", 0), ("from third_party import _helper\n", 0), ("_helper = 1\n", 1)],
)
def test_private_reads_need_a_definition_in_the_target_module(
    tmp_path: Path, definitions: str, count: int
) -> None:
    root = _symbol_project(tmp_path, "import app.service as s\ns._helper()")
    write_project(root, {"app/service.py": definitions})
    assert len(violations(root, SELECT)) == count


@pytest.mark.parametrize("with_init", [True, False])
def test_nested_relative_imports_and_namespace_source_layouts(
    tmp_path: Path, with_init: bool
) -> None:
    files = {
        "smelt.yml": "version: 5\nproject: {root_packages: [app], source_roots: [src]}\n",
        "src/app/feature/client.py": "from ..service import _helper\n",
        "src/app/service.py": "def _helper(): pass\n",
    }
    if with_init:
        files.update({"src/app/__init__.py": "", "src/app/feature/__init__.py": ""})
    root = write_project(tmp_path, files)
    [finding] = violations(root, SELECT)
    assert finding.path == "src/app/feature/client.py"
    assert finding.expected is not None
    assert finding.expected["private_target"] == "app.service._helper"


def test_reexported_module_aliases_and_private_symbol_chains(tmp_path: Path) -> None:
    root = _symbol_project(
        tmp_path,
        "from .bridge import service as s\ns._helper()\n"
        "from .bridge import _helper\nfrom .bridge import _external\n",
    )
    write_project(
        root,
        {
            "app/bridge.py": "from . import service\nfrom .service import _helper\n"
            "from third_party import _external\n"
        },
    )
    found = [v for v in violations(root, SELECT) if v.path == "app/client.py"]
    assert [v.line for v in found] == [2, 3]
    assert all(
        v.expected and v.expected["defined_in"] == "app.service._helper" for v in found
    )


OWNER = """\
class Images:
    def retain_message(self, message):
        return message

class SessionLog:
    _shared = 1

    def __init__(self):
        self._images = Images()
        self._count = 0

    def _flush(self):
        return None
"""


@pytest.mark.parametrize(
    ("expression", "operation", "attribute"),
    [
        ("return log._images", "read", "_images"),
        ("log._images = None", "write", "_images"),
        ("log._flush()", "call", "_flush"),
        ("log._count += 1", "update", "_count"),
        ("del log._images", "delete", "_images"),
        ("return log._images.retain_message('message')", "read", "_images"),
    ],
)
def test_reports_resolved_private_operations(
    tmp_path: Path, expression: str, operation: str, attribute: str
) -> None:
    source = f"from app.session import SessionLog\ndef persist(log: SessionLog):\n    {expression}\n"
    root = _attribute_project(tmp_path, source)
    [finding] = violations(root, SELECT)
    assert (finding.code, finding.path, finding.line) == (
        "visibility/foreign-private-access",
        "app/client.py",
        3,
    )
    assert finding.target_module == f"app.session.SessionLog.{attribute}"
    assert finding.expected == {
        "kind": "attribute",
        "boundary": "module",
        "owner_module": "app.session",
        "owner_class": "app.session.SessionLog",
        "receiver_type": "app.session.SessionLog",
        "attribute": attribute,
        "operation": operation,
        "automatic_rewrite": False,
    }
    assert (root / "app/client.py").read_text() == source


@pytest.mark.parametrize(
    "declaration",
    [
        "def __init__(self, log: SessionLog):\n        self.log = log",
        "log: SessionLog",
        "@property\n    def log(self) -> SessionLog:\n        return resolve_log()",
        "@cached_property\n    def log(self) -> 'SessionLog':\n        return resolve_log()",
    ],
)
def test_resolves_stored_collaborators_and_property_return_annotations(
    tmp_path: Path, declaration: str
) -> None:
    source = f"from functools import cached_property\nfrom app.session import SessionLog\nclass Inbox:\n    {declaration}\n\n    async def persist(self, message):\n        return await self.log._images.retain_message(message)\n"
    [finding] = violations(_attribute_project(tmp_path, source), SELECT)
    assert finding.target_module == "app.session.SessionLog._images"


@pytest.mark.parametrize(
    "source",
    [
        "from app.session import SessionLog\ndef persist():\n    log = SessionLog()\n    return log._images\n",
        "from app.session import SessionLog\ndef persist():\n    log: SessionLog\n    return log._images\n",
        "from app.session import SessionLog\nlog = SessionLog()\nvalue = log._images\n",
        "from app.session import SessionLog\nvalue = SessionLog()._images\n",
        "from app.session import SessionLog\nvalue = SessionLog._shared\n",
        "import app.session as session\ndef persist(log: session.SessionLog):\n    return log._images\n",
        "from .session import SessionLog as Log\ndef persist(log: 'Log'):\n    return log._images\n",
        "from app import PublicLog as Log\ndef persist(log: Log):\n    return log._images\n",
        "from typing import Annotated\nfrom app.session import SessionLog\ndef persist(log: Annotated[SessionLog, 'scope']):\n    return log._images\n",
    ],
)
def test_resolves_annotations_constructors_aliases_and_reexports(
    tmp_path: Path, source: str
) -> None:
    root = _attribute_project(tmp_path, source)
    write_project(
        root, {"app/__init__.py": "from .session import SessionLog as PublicLog\n"}
    )
    [finding] = violations(root, SELECT)
    attribute = "_shared" if "._shared" in source else "_images"
    assert finding.target_module == f"app.session.SessionLog.{attribute}"


def test_inherited_members_keep_the_defining_class_owner(tmp_path: Path) -> None:
    root = _attribute_project(
        tmp_path,
        "from app.special import SpecialLog\ndef persist(log: SpecialLog):\n    return log._images\n",
    )
    write_project(
        root,
        {
            "app/special.py": "from .session import SessionLog\nclass SpecialLog(SessionLog):\n    pass\n"
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.expected is not None
    assert finding.expected["receiver_type"] == "app.special.SpecialLog"
    assert finding.expected["owner_class"] == "app.session.SessionLog"


def test_private_property_ownership_is_reported(tmp_path: Path) -> None:
    root = _attribute_project(
        tmp_path,
        "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return log._images\n",
        owner=OWNER.replace(
            "    def __init__(self):\n        self._images = Images()\n        self._count = 0",
            "    @property\n    def _images(self) -> Images:\n        return Images()",
        ),
    )
    [finding] = violations(root, SELECT)
    assert finding.target_module == "app.session.SessionLog._images"


def test_same_module_cooperation_and_own_inherited_receiver_accesses_are_allowed(
    tmp_path: Path,
) -> None:
    source = "from app.session import SessionLog\nclass SpecialLog(SessionLog):\n    def persist(self):\n        return self._images\n    @classmethod\n    def shared(cls):\n        return cls._shared\n"
    root = _attribute_project(
        tmp_path,
        source,
        owner=OWNER + "\ndef cooperate(log: SessionLog):\n    return log._images\n",
    )
    assert violations(root, SELECT) == []


def test_staticmethod_parameter_named_self_is_not_an_own_receiver(
    tmp_path: Path,
) -> None:
    root = _attribute_project(
        tmp_path,
        "from app.session import SessionLog\nclass Inbox:\n    @staticmethod\n    def persist(self: SessionLog):\n        return self._images\n",
    )
    [finding] = violations(root, SELECT)
    assert finding.target_module == "app.session.SessionLog._images"


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "def persist(log):\n    return log._images\n", id="untyped-receiver"
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist():\n    log = factory()\n    return log._images\n",
            id="unknown-factory",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef factory() -> SessionLog:\n    return SessionLog()\ndef persist():\n    return factory()._images\n",
            id="annotated-factory",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist(log: SessionLog):\n    if condition:\n        log = unknown()\n    return log._images\n",
            id="conditional-rebinding",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist():\n    SessionLog = factory\n    return SessionLog()._images\n",
            id="shadowed-class",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return log.__dict__\n",
            id="dunder",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return log._unknown\n",
            id="unknown-member",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist(log: SessionLog | Other):\n    return log._images\n",
            id="union",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist(log: list[SessionLog]):\n    return log._images\n",
            id="collection",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return [log._images for log in values]\n",
            id="comprehension-shadowing",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return lambda log: log._images\n",
            id="lambda-shadowing",
        ),
        pytest.param(
            "from app.session import SessionLog\ndef persist():\n    from somewhere import SessionLog\n    return SessionLog()._images\n",
            id="local-import",
        ),
    ],
)
def test_skips_unresolved_shadowed_rebound_dynamic_and_dunder_accesses(
    tmp_path: Path, source: str
) -> None:
    assert violations(_attribute_project(tmp_path, source), SELECT) == []


def test_skips_ambiguous_inherited_ownership(tmp_path: Path) -> None:
    root = _attribute_project(
        tmp_path,
        "from app.special import SpecialLog\ndef persist(log: SpecialLog):\n    return log._images\n",
    )
    write_project(
        root,
        {
            "app/special.py": "from .session import SessionLog\nclass Other: pass\nclass SpecialLog(Other, SessionLog): pass\n"
        },
    )
    assert violations(root, SELECT) == []


def test_unknown_class_decorators_do_not_establish_receiver_types(
    tmp_path: Path,
) -> None:
    root = _attribute_project(
        tmp_path,
        "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return log._images\n",
        owner=OWNER.replace("class SessionLog:", "@replace_class\nclass SessionLog:"),
    )
    assert violations(root, SELECT) == []


def test_global_package_boundary_keeps_subpackages_separate(tmp_path: Path) -> None:
    source = "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return log._images\n"
    root = _attribute_project(
        tmp_path, source, settings="style: {private_attribute_boundary: package}\n"
    )
    write_project(root, {"app/runtime/__init__.py": "", "app/runtime/inbox.py": source})
    [finding] = violations(root, SELECT)
    assert finding.path == "app/runtime/inbox.py"


def test_closest_package_boundary_overrides_the_global_default(tmp_path: Path) -> None:
    source = "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return log._images\n"
    root = _attribute_project(
        tmp_path,
        source,
        settings="""\
style:
  private_attribute_boundary: package
overrides:
  strict: {match: app, style: {private_attribute_boundary: module}}
  inner: {match: app.runtime, style: {private_attribute_boundary: package}}
""",
    )
    write_project(
        root,
        {
            "app/runtime/__init__.py": "",
            "app/runtime/logs.py": OWNER,
            "app/runtime/inbox.py": source.replace("app.session", "app.runtime.logs"),
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.path == "app/client.py"


def test_package_initializer_shares_its_package_boundary(tmp_path: Path) -> None:
    root = _attribute_project(
        tmp_path,
        "from app import SessionLog\ndef persist(log: SessionLog):\n    return log._images\n",
        settings="style: {private_attribute_boundary: package}\n",
    )
    write_project(root, {"app/__init__.py": OWNER})
    assert violations(root, SELECT) == []


def test_opt_in_package_off_suppression_and_test_exclusion(tmp_path: Path) -> None:
    source = "from app.session import SessionLog\ndef persist(log: SessionLog):\n    return log._images\n"
    root = _attribute_project(
        tmp_path, source, settings="style: {private_attribute_boundary: module}\n"
    )
    assert [v.code for v in violations(root)] == ["visibility/foreign-private-access"]
    write_project(
        root,
        {
            "smelt.yml": CONFIG
            + """\
rules: {visibility/foreign-private-access: on}
overrides:
  quiet: {match: app.quiet, rules: {visibility/foreign-private-access: off}}
""",
            "app/quiet/__init__.py": "",
            "app/quiet/client.py": source,
            "app/intentional.py": source.replace(
                "return log._images",
                "return log._images  # smelt: ignore[visibility/foreign-private-access] -- reviewed storage adapter",
            ),
            "tests/test_client.py": source,
        },
    )
    [finding] = violations(root)
    assert finding.path == "app/client.py"


@pytest.mark.parametrize("owner", ["session", "alternate"])
def test_reexported_owner_resolves_through_the_facade(
    tmp_path: Path, owner: str
) -> None:
    root = _attribute_project(
        tmp_path,
        "from app import PublicLog\ndef persist(log: PublicLog):\n    return log._images\n",
    )
    write_project(
        root,
        {
            "app/__init__.py": f"from .{owner} import SessionLog as PublicLog\n",
            "app/alternate.py": OWNER,
        },
    )
    [finding] = violations(root, SELECT)
    assert finding.target_module == f"app.{owner}.SessionLog._images"


@pytest.mark.parametrize(
    "settings",
    [
        "style: {private_attribute_boundary: tree}",
        "overrides: {bad: {match: app, style: {private_attribute_boundary: tree}}}",
    ],
)
def test_rejects_invalid_boundaries(tmp_path: Path, settings: str) -> None:
    with pytest.raises(ConfigError, match=r"private.attribute"):
        violations(_attribute_project(tmp_path, "", settings=settings), SELECT)


def test_later_private_boundary_wins_for_same_package(tmp_path: Path) -> None:
    source = "from app.session import SessionLog\ndef persist(log: SessionLog): return log._images\n"
    settings = "overrides:\n  a: {match: app, style: {private_attribute_boundary: module}}\n  b: {match: app, style: {private_attribute_boundary: package}}\n"
    root = _attribute_project(tmp_path, source, settings=settings)
    assert violations(root, SELECT) == []


def _attribute_project(
    tmp_path: Path, source: str, *, settings: str = "", owner: str = OWNER
) -> Path:
    return write_project(
        tmp_path,
        {
            "smelt.yml": CONFIG + settings,
            "app/__init__.py": "",
            "app/session.py": owner,
            "app/client.py": source,
        },
    )


def test_attribute_package_boundary_does_not_relax_private_symbols(
    tmp_path: Path,
) -> None:
    source = (
        "from app.session import SessionLog, _helper\n"
        "def persist(log: SessionLog):\n"
        "    return _helper(log._images)\n"
    )
    root = _attribute_project(
        tmp_path,
        source,
        settings="style: {private_attribute_boundary: package}\n",
        owner=OWNER + "def _helper(value):\n    return value\n",
    )
    found = violations(root, SELECT)
    assert [(v.expected or {})["kind"] for v in found] == ["symbol"]
    root = _attribute_project(
        tmp_path,
        source,
        owner=OWNER + "def _helper(value):\n    return value\n",
    )
    found = violations(root, SELECT)
    assert sorted((v.expected or {})["kind"] for v in found) == ["attribute", "symbol"]


_FAMILY = (
    "class Base:\n"
    "    def __init__(self) -> None:\n"
    "        self._live = False\n"
    "class One(Base):\n"
    "    pass\n"
    "class Two(Base):\n"
    "    pass\n"
    "class Other:\n"
    "    def __init__(self) -> None:\n"
    "        self._live = True\n"
)


@pytest.mark.parametrize(
    "annotation",
    ["One | Two", "Union[One, Two]", "One | Two | None", "Optional[One]"],
)
def test_a_union_of_classes_with_one_owner_reports_the_access(
    tmp_path: Path, annotation: str
) -> None:
    source = (
        "from typing import Optional, Union\n"
        "from app.session import One, Two\n"
        f"def union(item: {annotation}) -> bool:\n"
        "    return item._live\n"
        f"def local() -> None:\n"
        f"    item: {annotation} = make()\n"
        "    item._live = True\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    found = violations(root, SELECT)

    assert [(v.line, (v.expected or {})["owner_class"]) for v in found] == [
        (4, "app.session.Base"),
        (7, "app.session.Base"),
    ]


@pytest.mark.parametrize(
    "annotation",
    ["One | Other", "One | Unknown", "One | int"],
)
def test_a_union_without_one_known_owner_stays_silent(
    tmp_path: Path, annotation: str
) -> None:
    source = (
        "from app.session import One, Other\n"
        "from elsewhere import Unknown\n"
        f"def union(item: {annotation}) -> bool:\n"
        "    return item._live\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    assert violations(root, SELECT) == []


_LOOKUP_IMPORTS = (
    "from collections.abc import AsyncIterable, Iterable, Mapping, Sequence\n"
    "from typing import Dict, List, Optional\n"
    "from app.session import One, Other, Two\n"
    "from elsewhere import Unknown\n"
)


@pytest.mark.parametrize(
    ("annotation", "lookup"),
    [
        ("dict[str, One]", "items['a']"),
        ("dict[str, One | Two]", "items['a']"),
        ("dict[str, One | Two]", "items.get('a')"),
        ("dict[str, One | None]", "items.get('a', None)"),
        ("Mapping[str, One]", "items['a']"),
        ("Dict[str, 'One']", "items.get('a')"),
        ("list[One]", "items[0]"),
        ("List[One | Two]", "items[-1]"),
        ("Sequence[One]", "items[0]"),
        ("tuple[One, ...]", "items[0]"),
        ("list[One]", "items[1:][0]"),
        ("dict[str, list[One]]", "items['a'][0]"),
        ("dict[str, One] | None", "items['a']"),
        ("Optional[dict[str, One]]", "items['a']"),
        ("'dict[str, One]'", "items['a']"),
    ],
)
def test_a_lookup_in_a_typed_collection_reports_the_access(
    tmp_path: Path, annotation: str, lookup: str
) -> None:
    source = _LOOKUP_IMPORTS + (
        f"def stored(items: {annotation}) -> None:\n"
        f"    item = {lookup}\n"
        "    item._live = True\n"
        f"def direct(items: {annotation}) -> bool:\n"
        f"    return {lookup}._live\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    found = violations(root, SELECT)

    assert [(v.line, (v.expected or {})["owner_class"]) for v in found] == [
        (7, "app.session.Base"),
        (9, "app.session.Base"),
    ]


@pytest.mark.parametrize(
    ("annotation", "lookup"),
    [
        pytest.param("dict[str, One]", "items", id="the mapping itself"),
        pytest.param("dict[One, str]", "items['a']", id="class is the key"),
        pytest.param("dict[str, One | Other]", "items['a']", id="two owners"),
        pytest.param("dict[str, One | Unknown]", "items['a']", id="unknown member"),
        pytest.param("dict[str, type[One]]", "items['a']", id="class object"),
        pytest.param("dict[str, One]", "items.get('a', make())", id="open default"),
        pytest.param("dict[str, One]", "items.get(*key)", id="unpacked arguments"),
        pytest.param("dict[str, One] | list[One]", "items[0]", id="two containers"),
        pytest.param("list[One]", "items[1:]", id="slice"),
        pytest.param("list[One]", "items.get(0)", id="get on a list"),
        pytest.param("One", "items['a']", id="subscript on a class"),
        pytest.param("set[One]", "items[0]", id="subscript on a set"),
        pytest.param("dict[str, One]", "items.values()", id="all values"),
    ],
)
def test_a_lookup_without_one_known_owner_stays_silent(
    tmp_path: Path, annotation: str, lookup: str
) -> None:
    source = _LOOKUP_IMPORTS + (
        f"def direct(items: {annotation}) -> bool:\n    return {lookup}._live\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    assert violations(root, SELECT) == []


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            "def read(items: dict[str, One]) -> bool:\n"
            "    items = make()\n"
            "    return items['a']._live\n",
            id="collection rebound",
        ),
        pytest.param(
            "def read(items: dict[str, One]) -> bool:\n"
            "    item = items['a']\n"
            "    if not item:\n"
            "        item = make()\n"
            "    return item._live\n",
            id="item rebound",
        ),
        pytest.param(
            "dict = make()\n"
            "def read(items: dict[str, One]) -> bool:\n"
            "    return items['a']._live\n",
            id="dict shadowed",
        ),
    ],
)
def test_a_lookup_through_a_rebound_name_stays_silent(
    tmp_path: Path, body: str
) -> None:
    root = _attribute_project(tmp_path, _LOOKUP_IMPORTS + body, owner=_FAMILY)

    assert violations(root, SELECT) == []


_DECLARE = (
    "    def __init__(self) -> None:\n        self._items: dict[str, One | Two] = {}\n"
)
_REPLACE = "    def replace(self, items) -> None:\n        self._items = items\n"


@pytest.mark.parametrize(
    "members",
    [
        _DECLARE + _REPLACE,
        _REPLACE + _DECLARE,
        "    _items = None\n" + _DECLARE,
        "    _items: dict[str, One | Two]\n" + _REPLACE,
        "    def __init__(self, items: dict[str, One | Two]) -> None:\n"
        "        self._items = items\n",
        "    @property\n    def _items(self) -> dict[str, One | Two]:\n"
        "        return make()\n",
    ],
)
def test_a_lookup_in_a_field_uses_its_declared_type(
    tmp_path: Path, members: str
) -> None:
    source = _LOOKUP_IMPORTS + (
        f"class Registry:\n{members}"
        "    def read(self, name: str) -> bool:\n"
        "        item = self._items.get(name)\n"
        "        return item._live\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    [finding] = violations(root, SELECT)

    assert finding.target_module == "app.session.Base._live"
    assert (finding.expected or {})["receiver_type"] == (
        "app.session.One | app.session.Two"
    )


@pytest.mark.parametrize(
    "members",
    [
        pytest.param(
            "    def __init__(self) -> None:\n        self._item = One()\n"
            "    def replace(self, item) -> None:\n        self._item = item\n",
            id="no declaration",
        ),
        pytest.param(
            "    _item: One\n"
            "    def __init__(self) -> None:\n        self._item: Two = make()\n",
            id="two declarations",
        ),
        pytest.param(
            "    _item: Unknown\n"
            "    def __init__(self) -> None:\n        self._item = One()\n",
            id="unknown declaration",
        ),
        pytest.param(
            "    @property\n    def _item(self) -> One:\n        return make()\n"
            "    _item = wrap(_item)\n",
            id="property replaced",
        ),
    ],
)
def test_a_field_without_one_known_type_stays_silent(
    tmp_path: Path, members: str
) -> None:
    source = _LOOKUP_IMPORTS + (
        f"class Holder:\n{members}"
        "    def read(self) -> bool:\n"
        "        return self._item._live\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    assert violations(root, SELECT) == []


@pytest.mark.parametrize(
    ("annotation", "loop"),
    [
        ("list[One]", "for item in items"),
        ("list[One | Two]", "for item in items"),
        ("list[One | None]", "for item in items"),
        ("list[One]", "for item in items[1:]"),
        ("tuple[One, ...]", "for item in items"),
        ("set[One]", "for item in items"),
        ("Sequence[One]", "for item in items"),
        ("Iterable[One]", "for item in items"),
        ("dict[str, One]", "for item in items.values()"),
        ("dict[str, One]", "for name, item in items.items()"),
        ("dict[str, list[One]]", "for item in items['a']"),
    ],
)
def test_a_loop_over_a_typed_collection_reports_the_access(
    tmp_path: Path, annotation: str, loop: str
) -> None:
    source = _LOOKUP_IMPORTS + (
        f"def visit(items: {annotation}) -> None:\n"
        f"    {loop}:\n"
        "        if ready():\n"
        "            item._live = True\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    [finding] = violations(root, SELECT)

    assert finding.line == 8
    assert finding.target_module == "app.session.Base._live"


@pytest.mark.parametrize(
    ("annotation", "loop"),
    [
        pytest.param("list[One | Other]", "for item in items", id="two owners"),
        pytest.param("list[One | Unknown]", "for item in items", id="unknown member"),
        pytest.param("tuple[One, Two]", "for item in items", id="fixed tuple"),
        pytest.param("dict[str, One]", "for item in items", id="keys"),
        pytest.param("dict[str, One]", "for item in items.items()", id="whole pair"),
        pytest.param("dict[str, One]", "for item, _ in items.items()", id="pair key"),
        pytest.param("list[One]", "for _, item in items", id="unpacked element"),
        pytest.param("One", "for item in items", id="iterated class"),
        pytest.param("list[One]", "for item in wrap(items)", id="unknown call"),
    ],
)
def test_a_loop_without_one_known_element_stays_silent(
    tmp_path: Path, annotation: str, loop: str
) -> None:
    source = _LOOKUP_IMPORTS + (
        f"def visit(items: {annotation}) -> None:\n"
        f"    {loop}:\n"
        "        item._live = True\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    assert violations(root, SELECT) == []


def test_an_async_loop_stays_silent(tmp_path: Path) -> None:
    source = _LOOKUP_IMPORTS + (
        "async def visit(items: AsyncIterable[One], more: Iterable[One]) -> None:\n"
        "    async for item in items:\n"
        "        item._live = True\n"
        "    async for other in more:\n"
        "        other._live = True\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    assert violations(root, SELECT) == []


def test_a_loop_target_is_known_only_inside_its_own_body(tmp_path: Path) -> None:
    source = _LOOKUP_IMPORTS + (
        "def visit(ones: list[One], groups: list[list[Two]], others) -> None:\n"
        "    for item in ones:\n"
        "        item._live = True\n"
        "    for item in others:\n"
        "        item._live = True\n"
        "    for group in groups:\n"
        "        for item in group:\n"
        "            item._live = True\n"
        "    item._live = True\n"
        "    for item in ones:\n"
        "        item._live = True\n"
        "        item = make()\n"
        "    for item in ones:\n"
        "        item._live = True\n"
        "        for item in others:\n"
        "            item._live = True\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    found = violations(root, SELECT)

    assert [(v.line, (v.expected or {})["receiver_type"]) for v in found] == [
        (7, "app.session.One"),
        (12, "app.session.Two"),
    ]


def test_a_loop_over_a_field_uses_its_declared_type(tmp_path: Path) -> None:
    source = _LOOKUP_IMPORTS + (
        f"class Registry:\n{_DECLARE}{_REPLACE}"
        "    def stop(self) -> None:\n"
        "        for item in self._items.values():\n"
        "            item._live = False\n"
    )
    root = _attribute_project(tmp_path, source, owner=_FAMILY)

    [finding] = violations(root, SELECT)

    assert finding.target_module == "app.session.Base._live"
